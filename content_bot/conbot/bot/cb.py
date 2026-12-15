"""Typed, compact callback payloads (<=64 bytes). aiogram validates types on unpack; anything that
does not parse or does not match a role-scoped router falls through to the stale/denied handler."""
from __future__ import annotations

from aiogram.filters.callback_data import CallbackData


class Nav(CallbackData, prefix="n"):
    to: str  # home | status | cancel


class AdminCb(CallbackData, prefix="ca"):
    """Content admin management (Main Admin)."""
    a: str
    id: int = 0
    p: int = 1
    f: str = "a"


class DestCb(CallbackData, prefix="ds"):
    a: str
    id: int = 0
    p: int = 1
    f: str = "a"


class AssignCb(CallbackData, prefix="as"):
    a: str  # dst (manage admins of destination) | adm (manage destinations of admin) | t (toggle)
    d: int = 0
    c: int = 0
    p: int = 1
    o: str = "d"  # origin view: d=destination, c=content admin


class PackCb(CallbackData, prefix="pk"):
    a: str
    id: int = 0
    p: int = 1
    f: str = "a"


class BuildCb(CallbackData, prefix="pb"):
    a: str
    id: int = 0
    n: int = 0
    p: int = 1


class UiPackCb(CallbackData, prefix="ui"):
    a: str  # confirm | cancel | reset


class ContentCb(CallbackData, prefix="ct"):
    a: str
    id: int = 0
    r: int = 0
    n: int = 0
    p: int = 1


class ReviewCb(CallbackData, prefix="rv"):
    a: str  # ok | no
    id: int  # content id
    r: int   # revision id (stale protection)


class JobCb(CallbackData, prefix="jb"):
    a: str
    id: int = 0
    p: int = 1
    f: str = "c"
