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
