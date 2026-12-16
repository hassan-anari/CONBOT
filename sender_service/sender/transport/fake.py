"""Deterministic fake transport for automated tests ONLY (enabled by SENDER_ALLOW_FAKE_TRANSPORT=1).

State is a JSON file so a separate test process can script behavior and read what was "sent":
{
  "account": {"user_id": 1, "premium": true, "authorized": true},
  "chats": {"-1001": {"title": "...", "type": "channel", "is_admin": true, "can_post": true}},
  "rules": [{"chat_id": -1001, "phase": "dispatch", "action": "flood|slowmode|session|timeout|permanent|nosend|ambiguous|crash_after_send|hang", "seconds": 3, "times": 1, "code": "no_post_rights"}]
}
Sends are appended to ``<state>.sent.jsonl`` and fsynced before dispatch returns.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from sender.transport.base import (
    AccountInfo,
    AmbiguousError,
    ChatInfo,
    FloodWait,
    NoSendError,
    OutgoingMessage,
    PermanentError,
    SessionUnavailable,
    SlowModeWait,
)

DEFAULT_STATE = {"account": {"user_id": 777000111, "premium": True, "authorized": True}, "chats": {}, "rules": []}


class FakeTransport:
    def __init__(self, state_path: Path | None = None, expected_user_id: int | None = None) -> None:
        self.state_path = Path(state_path) if state_path else None
        self.expected = expected_user_id
        self._memory: dict = json.loads(json.dumps(DEFAULT_STATE))
        self.sent: list[dict] = []
        self._next_id = 100
        self.started = False

    # helpers usable from in-process tests
    def state(self) -> dict:
        if self.state_path and self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return self._memory

    def save(self, state: dict) -> None:
        if self.state_path:
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state))
            os.replace(tmp, self.state_path)
        else:
            self._memory = state

    def add_chat(self, chat_id: int, **info: Any) -> None:
        state = self.state()
        state["chats"][str(chat_id)] = {"title": f"chat {chat_id}", "type": "channel", "is_admin": True,
                                        "can_post": True, **info}
        self.save(state)

    def add_rule(self, **rule: Any) -> None:
        state = self.state()
        state["rules"].append({"times": 1, "phase": "dispatch", **rule})
        self.save(state)

    def set_account(self, **values: Any) -> None:
        state = self.state()
        state["account"].update(values)
        self.save(state)

    def sent_log(self) -> list[dict]:
        if self.state_path:
            log = self.state_path.with_suffix(".sent.jsonl")
            if not log.exists():
                return []
            return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
        return list(self.sent)

    # transport protocol
    async def start(self) -> None:
        account = self.state()["account"]
        if not account.get("authorized", True):
            raise SessionUnavailable("session_unauthorized")
        self.started = True

    async def stop(self) -> None:
        self.started = False

    async def get_account(self) -> AccountInfo:
        account = self.state()["account"]
        if not account.get("authorized", True):
            raise SessionUnavailable("session_unauthorized")
        if self.expected is not None and int(account["user_id"]) != int(self.expected):
            raise SessionUnavailable("wrong_account")
        return AccountInfo(int(account["user_id"]), bool(account.get("premium")))

    async def inspect(self, chat_ref: int | str) -> ChatInfo:
        state = self.state()
        key = str(chat_ref)
        if key.startswith("@"):
            key = next((k for k, v in state["chats"].items() if v.get("username") == key[1:]), key)
        info = state["chats"].get(key)
        if info is None:
            raise PermanentError("chat_not_found")
        if info.get("type") == "private":
            raise PermanentError("private_chat_not_allowed")
        return ChatInfo(int(key), info.get("title", ""), info.get("type", "channel"),
                        bool(info.get("is_admin")), bool(info.get("can_post")))

    def _take_rule(self, chat_id: int, phase: str) -> dict | None:
        state = self.state()
        for rule in state["rules"]:
            if int(rule.get("chat_id", chat_id)) == chat_id and rule.get("phase", "dispatch") == phase \
                    and rule.get("times", 1) > 0:
                rule["times"] = rule.get("times", 1) - 1
                self.save(state)
                return rule
        return None

    async def _apply(self, rule: dict | None) -> str | None:
        if rule is None:
            return None
        action = rule["action"]
        if action == "flood":
            raise FloodWait(int(rule.get("seconds", 1)))
        if action == "slowmode":
            raise SlowModeWait(int(rule.get("seconds", 1)))
        if action == "session":
            raise SessionUnavailable(rule.get("code", "session_unavailable"))
        if action == "timeout":
            raise AmbiguousError("dispatch_timeout")
        if action == "permanent":
            raise PermanentError(rule.get("code", "no_post_rights"))
        if action == "nosend":
            raise NoSendError(rule.get("code", "upload_failed"))
        if action == "ambiguous":
            raise AmbiguousError(rule.get("code", "connection_lost"))
        if action == "hang":
            await asyncio.sleep(float(rule.get("seconds", 3600)))
        return action

    async def prepare(self, chat_id: int, message: OutgoingMessage) -> Any:
        info = self.state()["chats"].get(str(chat_id))
        if info is None:
            raise PermanentError("chat_not_found")
        await self._apply(self._take_rule(chat_id, "prepare"))
        for item in (message.items or [message]):
            if item.asset_path is not None and not Path(item.asset_path).is_file():
                raise NoSendError("asset_missing")
        return {"chat_id": chat_id}

    async def dispatch(self, chat_id: int, message: OutgoingMessage, prepared: Any,
                       random_ids: list[int]) -> list[int]:
        info = self.state()["chats"].get(str(chat_id), {})
        if not info.get("can_post", False):
            raise PermanentError("no_post_rights")
        action = await self._apply(self._take_rule(chat_id, "dispatch"))
        record = {"chat_id": chat_id, "type": message.type, "random_ids": random_ids,
                  "text": message.text, "entities": message.entities,
                  "items": [{"type": i.type, "text": i.text, "entities": i.entities,
                             "size": Path(i.asset_path).stat().st_size if i.asset_path else 0}
                            for i in message.items],
                  "asset_size": Path(message.asset_path).stat().st_size if message.asset_path else 0}
        base = 1000 + 10 * len(self.sent_log())
        ids = [base + offset for offset in range(len(random_ids))]
        record["message_ids"] = ids
        self.sent.append(record)
        if self.state_path:
            log = self.state_path.with_suffix(".sent.jsonl")
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        if action == "crash_after_send":
            os._exit(17)  # simulate a crash after Telegram accepted but before the result is persisted
        return ids
