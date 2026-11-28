from __future__ import annotations


class DomainError(Exception):
    """A rule of the application was violated. Mapped to an HTTP error by the API layer."""

    def __init__(self, message: str, status_code: int = 409, code: str = "conflict", details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class NotFound(DomainError):
    def __init__(self, what: str):
        super().__init__(f"{what} not found", 404, "not_found")


class BriefNotConfirmed(DomainError):
    def __init__(self) -> None:
        super().__init__("The purchasing brief must be confirmed before research and candidate evaluation.", 409, "brief_not_confirmed")
