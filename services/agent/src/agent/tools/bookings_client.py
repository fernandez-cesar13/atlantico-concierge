"""HTTP client of the simulated bookings API (docs/spec.md 7.1, T4.1).

- Every request has a timeout and sends ``X-API-Key``.
- Only GET requests are retried, and only on safe failures (timeout, connection error, 5xx):
  3 attempts in total with exponential backoff. POST requests are sent once.
- Failures become ``BookingsApiError`` with the common error ``code`` of 7.1, or
  ``BookingsUnavailableError`` when the API cannot be reached or fails on its side.

Results are the JSON bodies as dicts: the tools pass them to the model as JSON text.
"""

import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger("agent.bookings_client")

DEFAULT_TIMEOUT_S = 5.0
GET_ATTEMPTS = 3
BACKOFF_BASE_S = 0.2


class BookingsApiError(Exception):
    """The bookings API answered with an error (``code`` from its common error body)."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


class BookingsUnavailableError(BookingsApiError):
    """The API timed out, could not be reached or failed with a 5xx."""


def _path_id(value: str) -> str:
    """A path segment: ``/`` and ``..`` from the model cannot change the route."""
    return quote(value, safe="")


class BookingsClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_S,
        get_attempts: int = GET_ATTEMPTS,
        backoff_base: float = BACKOFF_BASE_S,
        sleep: Callable[[float], None] = time.sleep,
        http: httpx.Client | None = None,
    ) -> None:
        """``http`` replaces the default client (tests pass the bookings app's TestClient);
        it then brings its own timeout."""
        self.timeout = timeout
        self.get_attempts = get_attempts
        self.backoff_base = backoff_base
        self._sleep = sleep
        self._api_key = api_key
        self._http = http or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout)

    def close(self) -> None:
        self._http.close()

    # --- Endpoints -------------------------------------------------------------------------

    def availability(
        self,
        *,
        check_in: str,
        check_out: str,
        adults: int,
        children: int = 0,
        room_type: str | None = None,
        rate_plan: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "check_in": check_in,
            "check_out": check_out,
            "adults": adults,
            "children": children,
            "room_type": room_type,
            "rate_plan": rate_plan,
        }
        return self._get("/v1/availability", {k: v for k, v in params.items() if v is not None})

    def create_booking_request(
        self, body: dict[str, Any], *, idempotency_key: str
    ) -> dict[str, Any]:
        return self._send(
            "POST",
            "/v1/booking-requests",
            json=body,
            headers={"Idempotency-Key": idempotency_key},
        )

    def get_booking(self, booking_id: str, last_name: str) -> dict[str, Any]:
        return self._get(f"/v1/bookings/{_path_id(booking_id)}", {"last_name": last_name})

    def request_late_checkout(
        self, booking_id: str, last_name: str, requested_time: str
    ) -> dict[str, Any]:
        return self._send(
            "POST",
            f"/v1/bookings/{_path_id(booking_id)}/late-checkout",
            json={"last_name": last_name, "requested_time": requested_time},
        )

    # --- Transport -------------------------------------------------------------------------

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        for attempt in range(1, self.get_attempts + 1):
            try:
                return self._send("GET", path, params=params)
            except BookingsUnavailableError as error:
                if attempt == self.get_attempts:
                    raise
                wait = self.backoff_base * 3 ** (attempt - 1)
                logger.warning(
                    "bookings.retry path=%s attempt=%d code=%s wait_s=%.2f",
                    path,
                    attempt,
                    error.code,
                    wait,
                )
                self._sleep(wait)
        raise AssertionError("unreachable")  # pragma: no cover

    def _send(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        try:
            response = self._http.request(
                method,
                path,
                headers={"X-API-Key": self._api_key, **(headers or {})},
                **kwargs,
            )
        except httpx.TimeoutException as error:
            raise BookingsUnavailableError(
                "bookings_timeout", f"the bookings API did not answer in {self.timeout} s"
            ) from error
        except httpx.TransportError as error:
            raise BookingsUnavailableError(
                "bookings_unavailable", f"the bookings API cannot be reached: {error}"
            ) from error
        if response.status_code >= 500:
            raise BookingsUnavailableError(
                "bookings_unavailable",
                f"the bookings API failed with HTTP {response.status_code}",
                status_code=response.status_code,
            )
        try:
            body: Any = response.json()
        except ValueError:
            body = None
        if response.is_success and isinstance(body, dict):
            return body
        error_body = body.get("error") if isinstance(body, dict) else None
        if isinstance(error_body, dict) and isinstance(error_body.get("code"), str):
            details = error_body.get("details")
            raise BookingsApiError(
                error_body["code"],
                str(error_body.get("message", "")),
                status_code=response.status_code,
                details=details if isinstance(details, dict) else {},
            )
        raise BookingsApiError(
            "unexpected_response",
            f"unexpected answer from the bookings API (HTTP {response.status_code})",
            status_code=response.status_code,
        )
