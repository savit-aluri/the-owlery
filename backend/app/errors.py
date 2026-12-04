"""The one error type the API returns to clients."""
from __future__ import annotations


class ApiError(Exception):
    """An error with an HTTP status, a stable machine code and a message safe to show people."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def bad(message: str, code: str = "invalid") -> ApiError:
    return ApiError(400, code, message)
