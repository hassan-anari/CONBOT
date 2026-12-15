from __future__ import annotations


class ConfigurationError(Exception):
    """Invalid configuration; messages never include secret values."""


class DomainError(Exception):
    """A business rule rejected the operation. ``code`` is stable and safe to log."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class NotFound(DomainError):
    def __init__(self, what: str = "entity") -> None:
        super().__init__("not_found", f"{what} not found")


class Conflict(DomainError):
    pass


class StaleAction(DomainError):
    def __init__(self) -> None:
        super().__init__("stale", "action is stale or already handled")


class Forbidden(DomainError):
    def __init__(self) -> None:
        super().__init__("forbidden", "operation not permitted")
