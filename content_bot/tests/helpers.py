from __future__ import annotations

from conbot.services.destinations import Inspection
from tests.conftest import ADMIN_1, AUTHOR

CHAT_A = -1001111111111
CHAT_B = -1002222222222


def setup_author(app, *, mode: str = "REVIEW_REQUIRED", chats=(CHAT_A,), uid: int = AUTHOR, name: str = "نویسنده"):
    admin = app.admins.register(ADMIN_1, uid, name)
    if mode != "REVIEW_REQUIRED":
        app.admins.set_mode(ADMIN_1, admin.id, mode)
    dest_ids = []
    for chat in chats:
        existing = [d for d in app.destinations.list("a", 1).items if d.chat_id == chat]
        if existing:
            dest = existing[0]
        else:
            dest = app.destinations.register(ADMIN_1, Inspection(chat, f"کانال {chat}", "channel", None, True, True,
                                                                 True, True))
        app.destinations.assign(ADMIN_1, dest.id, admin.id)
        dest_ids.append(dest.id)
    return admin, dest_ids


def register_pack(app, name="happy", emojis=(("101", "😀"), ("102", "❤️"))):
    from tests.fakes import sticker_set

    return app.packs.register(ADMIN_1, sticker_set(name, list(emojis)))
