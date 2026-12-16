from __future__ import annotations

import logging
import re

_PATTERNS = [
    (re.compile(r"\b\d{5,}:[A-Za-z0-9_-]{30,}\b"), "<redacted-bot-token>"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer <redacted>"),
    (re.compile(r"(?i)(api[_-]?hash|api[_-]?key|authorization|password)(\s*[=:]\s*)\S+"), r"\1\2<redacted>"),
    (re.compile(r"\b[0-9a-f]{32}\b"), "<redacted-hex32>"),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        record.msg = redact(message)
        record.args = ()
        return True


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # aiogram event logs can include message payloads; keep them at WARNING.
    logging.getLogger("aiogram").setLevel(logging.WARNING)
    logging.getLogger("alembic").setLevel(logging.WARNING)
