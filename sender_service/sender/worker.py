"""Delivery worker: fair multi-client scheduling, bounded concurrency, FloodWait, retries, recovery.

Durability rules (docs/SENDER_API.md): intent is persisted before each send request and the result
after it. A failure that is not a confirmed no-send becomes ``delivery_unknown`` and is never retried.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sender.account import AccountMonitor
from sender.db import utcnow
from sender.models import CANCELLED, DELIVERY_UNKNOWN, FAILED, RETRY_WAIT, SENT
from sender.payload import MAX_CAPTION_UTF16_NON_PREMIUM, max_caption_len
from sender.service import ClaimedTarget, SenderCore
from sender.transport.base import (
    AmbiguousError,
    FloodWait,
    NoSendError,
    OutgoingMessage,
    PermanentError,
    SessionUnavailable,
    Transport,
)

LOGGER = logging.getLogger("sender.worker")


class DeliveryWorker:
    def __init__(self, core: SenderCore, transport: Transport, monitor: AccountMonitor, *,
                 concurrency: int, max_attempts: int, poll_seconds: float) -> None:
        self.core = core
        self.transport = transport
        self.monitor = monitor
        self.concurrency = concurrency
        self.max_attempts = max_attempts
        self.poll_seconds = poll_seconds
        self._inflight: dict[int, asyncio.Task] = {}
        self._inflight_chats: set[int] = set()
        self._last_client: str | None = None

    # ---- scheduling --------------------------------------------------------------------------
    def pick(self, candidates: list[tuple[int, str, int]], slots: int) -> list[int]:
        """Round-robin across clients (fairness), skipping chats with a send already in flight."""
        per_client: dict[str, list[tuple[int, int]]] = {}
        for target_id, client_id, chat_id in candidates:
            if target_id in self._inflight or chat_id in self._inflight_chats:
                continue
            per_client.setdefault(client_id, []).append((target_id, chat_id))
        clients = sorted(per_client)
        if self._last_client in clients:
            i = clients.index(self._last_client) + 1
            clients = clients[i:] + clients[:i]
        chosen: list[int] = []
        chats: set[int] = set()
        while slots > 0 and any(per_client.values()):
            for client_id in clients:
                queue = per_client[client_id]
                while queue and queue[0][1] in chats:
                    queue.pop(0)
                if not queue or slots <= 0:
                    continue
                target_id, chat_id = queue.pop(0)
                chosen.append(target_id)
                chats.add(chat_id)
                self._last_client = client_id
                slots -= 1
        return chosen

    async def tick(self) -> int:
        """One scheduling pass. Returns the number of deliveries started."""
        now = utcnow()
        flood_until = self.core.flood_wait_until()
        if flood_until is not None and flood_until > now:
            return 0
        slots = self.concurrency - len(self._inflight)
        if slots <= 0:
            return 0
        candidates = self.core.due_candidates(now)
        if not candidates:
            return 0
        status = await self.monitor.fresh()
        if not status.ready:
            return 0
        started = 0
        for target_id in self.pick(candidates, slots):
            claimed = self.core.claim(target_id, utcnow())
            if claimed is None:
                continue
            self._inflight_chats.add(claimed.chat_id)
            task = asyncio.create_task(self._deliver_guarded(claimed))
            self._inflight[target_id] = task
            started += 1
        return started

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.tick()
            except Exception:
                LOGGER.exception("worker tick failed")
            try:
                await asyncio.wait_for(stop.wait(), self.poll_seconds)
            except asyncio.TimeoutError:
                pass
        await self.drain()

    async def drain(self, timeout: float = 30.0) -> None:
        if self._inflight:
            await asyncio.wait(list(self._inflight.values()), timeout=timeout)

    async def run_until_idle(self, max_rounds: int = 200) -> None:
        """Test helper: tick until nothing is due or in flight."""
        for _ in range(max_rounds):
            started = await self.tick()
            if self._inflight:
                await asyncio.wait(list(self._inflight.values()))
            elif not started:
                return

    # ---- delivery ----------------------------------------------------------------------------
    async def _deliver_guarded(self, claimed: ClaimedTarget) -> None:
        try:
            await self.deliver(claimed)
        except Exception:
            LOGGER.exception("unexpected delivery failure target=%s", claimed.target_id)
        finally:
            self._inflight.pop(claimed.target_id, None)
            self._inflight_chats.discard(claimed.chat_id)

    def _outgoing(self, claimed: ClaimedTarget, message: dict) -> OutgoingMessage:
        def asset(item: dict):
            path = self.core.asset_path(item["asset_id"], claimed.client_id)
            if path is None:
                raise PermanentError("asset_missing")
            return path

        if message["type"] == "text":
            return OutgoingMessage("text", message["text"], message["entities"], message.get("link_preview", False))
        if message["type"] == "album":
            items = [OutgoingMessage(i["type"], i["caption"], i["entities"], asset_path=asset(i),
                                     attributes=i["attributes"]) for i in message["items"]]
            return OutgoingMessage("album", items=items)
        return OutgoingMessage(message["type"], message["caption"], message["entities"], asset_path=asset(message),
                               attributes=message["attributes"])

    async def deliver(self, claimed: ClaimedTarget) -> None:
        core = self.core
        status = await self.monitor.fresh()
        if not status.ready:
            core.finish(claimed, state=RETRY_WAIT, outcome="transient", error_code=status.error_code or "account_not_ready",
                        error_message="sender account not ready", next_attempt_at=utcnow() + core.backoff(1))
            return
        needs_premium = claimed.has_custom_emoji or max_caption_len(claimed.payload) > MAX_CAPTION_UTF16_NON_PREMIUM
        if needs_premium and not status.premium:
            # Never strip custom emoji or truncate captions: fail clearly instead.
            core.finish(claimed, state=FAILED, outcome="permanent", error_code="premium_unavailable",
                        error_message="Premium is required for this payload")
            return
        for index, message in enumerate(claimed.payload["messages"]):
            if claimed.progress[index].get("message_ids"):
                continue  # already published on an earlier attempt
            stage = "prepare"
            try:
                outgoing = self._outgoing(claimed, message)
                prepared = await self.transport.prepare(claimed.chat_id, outgoing)
                random_ids = core.persist_intent(claimed, index)
                if random_ids is None:
                    core.finish(claimed, state=CANCELLED, outcome="cancelled", error_code="cancelled")
                    return
                stage = "dispatch"
                message_ids = await self.transport.dispatch(claimed.chat_id, outgoing, prepared, random_ids)
            except FloodWait as exc:
                until = utcnow() + timedelta(seconds=exc.seconds)
                core.extend_flood_wait(until)
                core.finish(claimed, state=RETRY_WAIT, outcome="flood_wait", error_code="flood_wait",
                            error_message=f"rate limited for {exc.seconds}s", next_attempt_at=until,
                            flood_wait=exc.seconds, revert_dispatch_index=index if stage == "dispatch" else None)
                return
            except NoSendError as exc:
                self._retry_or_fail(claimed, exc.code, index if stage == "dispatch" else None)
                return
            except PermanentError as exc:
                core.finish(claimed, state=FAILED, outcome="permanent", error_code=exc.code,
                            error_message="rejected by Telegram", revert_dispatch_index=index if stage == "dispatch" else None)
                return
            except SessionUnavailable as exc:
                if stage == "dispatch":
                    core.finish(claimed, state=DELIVERY_UNKNOWN, outcome="ambiguous", error_code=exc.code,
                                error_message="session lost during send")
                else:
                    self._retry_or_fail(claimed, exc.code, None)
                return
            except AmbiguousError as exc:
                core.finish(claimed, state=DELIVERY_UNKNOWN, outcome="ambiguous", error_code=exc.code,
                            error_message="outcome unknown; not retried automatically")
                return
            except Exception as exc:
                if stage == "prepare":
                    self._retry_or_fail(claimed, "prepare_failed", None)
                else:
                    core.finish(claimed, state=DELIVERY_UNKNOWN, outcome="ambiguous", error_code="unexpected_error",
                                error_message=type(exc).__name__)
                return
            core.persist_sent_message(claimed, index, message_ids)
        core.finish(claimed, state=SENT, outcome="sent")

    def _retry_or_fail(self, claimed: ClaimedTarget, code: str, revert_index: int | None) -> None:
        failures = self.core.transient_failures(claimed.target_id) + 1
        if failures >= self.max_attempts:
            self.core.finish(claimed, state=FAILED, outcome="transient", error_code=code,
                             error_message="retry limit reached", revert_dispatch_index=revert_index)
            return
        self.core.finish(claimed, state=RETRY_WAIT, outcome="transient", error_code=code,
                         error_message="temporary failure; will retry",
                         next_attempt_at=utcnow() + self.core.backoff(failures), revert_dispatch_index=revert_index)
