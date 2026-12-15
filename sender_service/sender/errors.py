from __future__ import annotations


class ConfigurationError(Exception):
    """Invalid or missing service configuration (message never contains secret values)."""


class SessionError(Exception):
    """The configured Telethon session is missing, unauthorized or belongs to the wrong account."""


class ApiError(Exception):
    """Error rendered through the documented API error envelope."""

    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None,
                 details: dict | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.details = details or {}
