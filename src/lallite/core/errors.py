"""Stable error codes (architecture §8.2)."""

from __future__ import annotations

from typing import Any

RETRYABLE = {"VERSION_CONFLICT", "RATE_LIMITED", "STORAGE_BUSY", "EVIDENCE_STALE", "AUTHORIZATION_CHANGED"}

CODES = {
    "INVALID_INPUT", "NOT_FOUND", "INVALID_STATE", "VERSION_CONFLICT", "PERMISSION_DENIED",
    "WORKSPACE_NOT_AUTHORIZED", "AUTHORIZATION_CHANGED", "AUTHORIZATION_PENDING", "EVIDENCE_MISMATCH",
    "EVIDENCE_STALE", "RATE_LIMITED", "OBSERVER_NOT_RUNNING", "OBSERVER_NOT_INSTALLED", "STORAGE_BUSY",
    "STORAGE_ERROR", "SCHEMA_TOO_NEW", "SCHEMA_TAMPERED", "LIMIT_EXCEEDED", "INTERNAL",
}


class LalLiteError(Exception):
    """An error with a stable code that the CLI and MCP layers report verbatim."""

    def __init__(self, code: str, message: str, **details: Any) -> None:
        assert code in CODES, code
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "retryable": self.retryable,
                "details": self.details}


def invalid(field: str, reason: str) -> LalLiteError:
    return LalLiteError("INVALID_INPUT", f"{field}: {reason}", field=field, reason=reason)
