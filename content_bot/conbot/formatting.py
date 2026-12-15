"""Persian/RTL presentation helpers (SIGBOT pattern: Persian digits, isolated copyable IDs)."""
from __future__ import annotations

import re
from datetime import datetime
from html import escape

from conbot.jalali import utc_to_tehran_parts

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
LRI, PDI, RLM = "\u2066", "\u2069", "\u200f"
_NUMERIC = re.compile(r"-?(?:0|[1-9][0-9]*)\Z")


def fa(value: object) -> str:
    return str(value).translate(PERSIAN_DIGITS)


def h(value: object) -> str:
    return escape(str(value), quote=False)


def copy_id(value: int | str) -> str:
    """Render a numeric Telegram ID left-to-right isolated inside RTL text, copyable via <code>."""
    text = str(value)
    if isinstance(value, bool) or not _NUMERIC.fullmatch(text):
        raise ValueError("identifier must be canonical ASCII numeric")
    return f"{LRI}<code>{escape(text)}</code>{PDI}"


def ltr(value: str) -> str:
    return f"{LRI}{escape(value)}{PDI}"


def tehran_datetime(value: datetime | None) -> str:
    if value is None:
        return "—"
    jy, jm, jd, hour, minute = utc_to_tehran_parts(value)
    return fa(f"{jy:04d}/{jm:02d}/{jd:02d} ساعت {hour:02d}:{minute:02d}")
