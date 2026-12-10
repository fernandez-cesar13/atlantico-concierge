"""Errors of the tools."""

from typing import Any


class ToolError(Exception):
    """A tool refused to run or failed; it reaches the model as an error result."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
