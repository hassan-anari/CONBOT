"""Test doubles: fake Sender HTTP client and Bot API chat fixtures (no network)."""
from __future__ import annotations

from aiogram.types import AcceptedGiftTypes, ChatFullInfo, ChatMemberAdministrator, ChatMemberMember, User

from conbot.sender_client import SenderApiError
from tests.tg import BOT_ID


class FakeSender:
    def __init__(self) -> None:
        self.chats: dict[int, dict] = {}
        self.calls: list[tuple] = []
        self.unavailable = False

    def add(self, chat_id: int, *, admin: bool = True, post: bool = True) -> None:
        self.chats[chat_id] = {"chat_id": chat_id, "title": f"chat {chat_id}", "type": "channel",
                               "sender_is_admin": admin, "sender_can_post": post, "usable": admin and post}

    async def inspect(self, chat):
        self.calls.append(("inspect", chat))
        if self.unavailable:
            from conbot.sender_client import SenderUnavailable

            raise SenderUnavailable("down")
        if chat not in self.chats:
            raise SenderApiError(422, "chat_not_found", "")
        return self.chats[chat]

    async def account_status(self, refresh: bool = False):
        return {"ready": True, "premium": True, "premium_ready": True, "error": None}

    async def health(self):
        return {"status": "ok"}

    async def aclose(self):
        return None


def full_chat(chat_id: int, title: str = "کانال تست", chat_type: str = "channel") -> ChatFullInfo:
    return ChatFullInfo(id=chat_id, type=chat_type, title=title, accent_color_id=0, max_reaction_count=0,
                        accepted_gift_types=AcceptedGiftTypes(unlimited_gifts=False, limited_gifts=False,
                                                              unique_gifts=False, premium_subscription=False,
                                                              gifts_from_channels=False))


def admin_member(can_post: bool = True) -> ChatMemberAdministrator:
    flags = {k: False for k in ("can_be_edited", "is_anonymous", "can_manage_chat", "can_delete_messages",
                                "can_manage_video_chats", "can_restrict_members", "can_promote_members",
                                "can_change_info", "can_invite_users", "can_post_stories", "can_edit_stories",
                                "can_delete_stories", "can_send_welcome_messages")}
    return ChatMemberAdministrator(user=User(id=BOT_ID, is_bot=True, first_name="b"), can_post_messages=can_post, **flags)


def plain_member() -> ChatMemberMember:
    return ChatMemberMember(user=User(id=BOT_ID, is_bot=True, first_name="b"))


def install_chats(session, chats: dict[int, tuple]) -> None:
    """chats: chat_id -> (ChatFullInfo, ChatMember). Unknown chats raise a Bot API error."""
    from aiogram.exceptions import TelegramBadRequest

    def get_chat(method):
        key = method.chat_id
        if isinstance(key, str):
            key = next((cid for cid, (c, _m) in chats.items() if f"@{c.username}" == key), key)
        if key not in chats:
            raise TelegramBadRequest(method=method, message="chat not found")
        return chats[key][0]

    def get_member(method):
        return chats[method.chat_id][1]

    session.responders["GetChat"] = get_chat
    session.responders["GetChatMember"] = get_member


def sticker(custom_id: str, emoji: str, *, adaptive: bool = False, set_name: str = "s"):
    from aiogram.types import Sticker

    return Sticker(file_id=f"file-{custom_id}", file_unique_id=f"u-{custom_id}", type="custom_emoji", width=100,
                   height=100, is_animated=False, is_video=False, emoji=emoji, set_name=set_name,
                   custom_emoji_id=custom_id, needs_repainting=adaptive)


def sticker_set(name: str, emojis: list[tuple[str, str]], *, adaptive: bool = False, kind: str = "custom_emoji",
                title: str | None = None):
    from aiogram.types import StickerSet

    return StickerSet(name=name, title=title or f"Pack {name}", sticker_type=kind,
                      stickers=[sticker(cid, e, adaptive=adaptive, set_name=name) for cid, e in emojis])


class StickerRegistry:
    """Mock Bot API sticker set storage: getStickerSet / createNewStickerSet / addStickerToSet."""

    def __init__(self, session) -> None:
        self.sets: dict = {}
        self.fail_add_once = False
        self._counter = 9000
        session.responders["GetStickerSet"] = self.get
        session.responders["CreateNewStickerSet"] = self.create
        session.responders["AddStickerToSet"] = self.add

    def put(self, s) -> None:
        self.sets[s.name] = s

    def get(self, method):
        from aiogram.exceptions import TelegramBadRequest

        if method.name not in self.sets:
            raise TelegramBadRequest(method=method, message="STICKERSET_INVALID")
        return self.sets[method.name]

    def _new(self, name, input_sticker, adaptive):
        self._counter += 1
        return sticker(str(self._counter), input_sticker.emoji_list[0], adaptive=adaptive, set_name=name)

    def create(self, method):
        adaptive = bool(method.needs_repainting)
        from aiogram.types import StickerSet

        self.sets[method.name] = StickerSet(name=method.name, title=method.title, sticker_type="custom_emoji",
                                            stickers=[self._new(method.name, s, adaptive) for s in method.stickers])
        return True

    def add(self, method):
        from aiogram.exceptions import TelegramBadRequest

        if self.fail_add_once:
            self.fail_add_once = False
            raise TelegramBadRequest(method=method, message="temporary")
        current = self.sets[method.name]
        adaptive = bool(current.stickers[0].needs_repainting)
        current.stickers.append(self._new(method.name, method.sticker, adaptive))
        return True


class FakeSenderJobs(FakeSender):
    """Stateful in-memory model of Sender API v1 job semantics (idempotency, cancel, results)."""

    def __init__(self) -> None:
        super().__init__()
        self.assets: dict[str, dict] = {}
        self.jobs: dict[str, dict] = {}
        self.by_key: dict[str, str] = {}
        self.fail_next: list[Exception] = []
        self.lose_response_once = False
        self.on_create = None
        self.cancel_calls: list[tuple] = []
        self.create_calls: list[str] = []
        self.bodies: list[str] = []
        self.release_calls: list[tuple] = []
        self.on_release = None

    async def upload_asset(self, path, *, sha256, mime_type, file_name):
        import hashlib

        data = path.read_bytes()
        assert hashlib.sha256(data).hexdigest() == sha256
        asset_id = f"as_{len(self.assets) + 1}"
        self.assets[asset_id] = {"size": len(data), "sha256": sha256, "mime_type": mime_type}
        return {"id": asset_id, "sha256": sha256, "size_bytes": len(data)}

    async def create_job(self, key, body):
        import json

        if isinstance(body, str):
            body = json.loads(body)
        self.create_calls.append(key)
        self.bodies.append(json.dumps(body, sort_keys=True))
        if self.fail_next:
            raise self.fail_next.pop(0)
        if self.on_create:
            hook, self.on_create = self.on_create, None
            hook()
        canonical = json.dumps(body, sort_keys=True)
        if key in self.by_key:
            job = self.jobs[self.by_key[key]]
            if job["_canonical"] != canonical:
                raise SenderApiError(409, "idempotency_conflict", "")
        else:
            job_id = f"jb_{len(self.jobs) + 1}"
            state = "held" if body.get("hold") else self._dispatch_state(body)
            self.jobs[job_id] = {"id": job_id, "state": state, "_canonical": canonical, "body": body,
                                 "targets": [{"chat_id": c, "state": state, "attempts": 0, "message_ids": [],
                                              "error": None, "sent_at": None} for c in body["targets"]]}
            self.by_key[key] = job_id
            job = self.jobs[job_id]
        if self.lose_response_once:
            self.lose_response_once = False
            from conbot.sender_client import SenderUnavailable

            raise SenderUnavailable("response lost")
        return self._public(job)

    @staticmethod
    def _dispatch_state(body):
        from datetime import datetime, timezone

        due = body.get("due_at")
        return "scheduled" if due and datetime.fromisoformat(due) > datetime.now(timezone.utc) else "queued"

    async def find_job_by_key(self, key):
        job_id = self.by_key.get(key)
        return self._public(self.jobs[job_id]) if job_id else None

    async def release_job(self, job_id, cancel_targets):
        self.release_calls.append((job_id, list(cancel_targets)))
        if self.fail_next:
            raise self.fail_next.pop(0)
        if self.on_release:
            hook, self.on_release = self.on_release, None
            hook()
        job = self.jobs[job_id]
        result = {"cancelled": [], "released": [], "not_cancellable": []}
        for t in job["targets"]:
            if t["chat_id"] in cancel_targets:
                if t["state"] in ("held", "queued", "scheduled", "retry_wait", "cancelled"):
                    t["state"] = "cancelled"
                    result["cancelled"].append(t["chat_id"])
                else:
                    result["not_cancellable"].append(t["chat_id"])
            elif t["state"] == "held":
                t["state"] = self._dispatch_state(job["body"])
                result["released"].append(t["chat_id"])
        job["released"] = True
        self._aggregate(job)
        return {"job": self._public(job), **result}

    def _public(self, job):
        import copy

        return copy.deepcopy({k: v for k, v in job.items() if not k.startswith("_") and k not in ("body", "released")})

    def _aggregate(self, job):
        states = {t["state"] for t in job["targets"]}
        terminal = {"sent", "failed", "cancelled", "delivery_unknown"}
        if len(states) == 1:
            job["state"] = states.pop()
        elif states - terminal:
            job["state"] = "in_progress"
        else:
            job["state"] = "partial" if "sent" in states else "mixed"

    def complete(self, job_id, outcomes: dict[int, tuple[str, list[int], str | None]]):
        job = self.jobs[job_id]
        for t in job["targets"]:
            if t["chat_id"] in outcomes:
                state, ids, err = outcomes[t["chat_id"]]
                t.update(state=state, message_ids=ids, attempts=1, error={"code": err} if err else None,
                         sent_at="2026-12-20T10:00:00+00:00" if state == "sent" else None)
        self._aggregate(job)

    async def get_job(self, job_id):
        return self._public(self.jobs[job_id])

    async def cancel_job(self, job_id, targets=None):
        self.cancel_calls.append((job_id, targets))
        job = self.jobs[job_id]
        result = {"cancelled": [], "in_flight": [], "already_sent": [], "not_cancellable": [], "not_in_job": []}
        for t in job["targets"]:
            if targets and t["chat_id"] not in targets:
                continue
            if t["state"] in ("held", "queued", "scheduled", "retry_wait", "cancelled"):
                t["state"] = "cancelled"
                result["cancelled"].append(t["chat_id"])
            elif t["state"] == "sending":
                result["in_flight"].append(t["chat_id"])
            elif t["state"] == "sent":
                result["already_sent"].append(t["chat_id"])
        self._aggregate(job)
        return {"job": self._public(job), **result}
