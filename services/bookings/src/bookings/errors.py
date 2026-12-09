"""Domain errors with the common error codes of docs/spec.md 7.1."""

from typing import Any

from bookings.models import ErrorCode

HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.INVALID_DATES: 422,
    ErrorCode.INVALID_PARTY: 422,
    ErrorCode.NO_AVAILABILITY: 409,
    ErrorCode.BOOKING_NOT_FOUND: 404,
    ErrorCode.LATE_CHECKOUT_DENIED: 409,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.VALIDATION_ERROR: 422,
}


class DomainError(Exception):
    """A rule of the bookings API was not met; the API turns it into the common error body."""

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        details: dict[str, Any] | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.status_code = status_code or HTTP_STATUS[code]
