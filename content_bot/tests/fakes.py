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
