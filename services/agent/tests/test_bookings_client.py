"""T4.1: HTTP client of the bookings API (timeouts, GET-only retries and error mapping)."""

import json

import httpx
import pytest
import respx

from agent.tools.bookings_client import (
    BookingsApiError,
    BookingsClient,
    BookingsUnavailableError,
)

BASE = "http://bookings.test"
KEY = "test-key"


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def client(sleeps: list[float]) -> BookingsClient:
    return BookingsClient(BASE, KEY, timeout=1.0, sleep=sleeps.append)


def _error(code: str, message: str = "boom", status: int = 422) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message, "details": {}}})


AVAILABILITY = {
    "check_in": "2026-12-20",
    "check_out": "2026-12-23",
    "nights": 3,
    "adults": 2,
    "children": 0,
    "currency": "EUR",
    "options": [],
    "alternatives": [],
}


@respx.mock
def test_availability_success_sends_key_and_params(client: BookingsClient) -> None:
    route = respx.get(f"{BASE}/v1/availability").respond(json=AVAILABILITY)
    result = client.availability(
        check_in="2026-12-20", check_out="2026-12-23", adults=2, children=0, room_type="STD"
    )
    assert result == AVAILABILITY
    request = route.calls.last.request
    assert request.headers["X-API-Key"] == KEY
    assert request.url.params["room_type"] == "STD"
    assert request.url.params["adults"] == "2"
    assert "rate_plan" not in request.url.params  # None values are not sent


@respx.mock
def test_4xx_maps_to_api_error_without_retry(client: BookingsClient, sleeps: list[float]) -> None:
    route = respx.get(f"{BASE}/v1/bookings/HAV-2026-0007").mock(
        return_value=_error("booking_not_found", "booking not found", 404)
    )
    with pytest.raises(BookingsApiError) as raised:
        client.get_booking("HAV-2026-0007", "Wrong")
    assert raised.value.status_code == 404
    assert raised.value.code == "booking_not_found"
    assert raised.value.message == "booking not found"
    assert route.call_count == 1
    assert sleeps == []


@respx.mock
def test_4xx_without_error_body_is_mapped(client: BookingsClient) -> None:
    respx.get(f"{BASE}/v1/availability").respond(400, text="bad")
    with pytest.raises(BookingsApiError) as raised:
        client.availability(check_in="2026-12-20", check_out="2026-12-23", adults=2)
    assert raised.value.code == "unexpected_response"
    assert raised.value.status_code == 400


@respx.mock
def test_5xx_on_get_is_retried_then_succeeds(client: BookingsClient, sleeps: list[float]) -> None:
    route = respx.get(f"{BASE}/v1/availability").mock(
        side_effect=[httpx.Response(503), httpx.Response(502), httpx.Response(200, json={})]
    )
    assert client.availability(check_in="2026-12-20", check_out="2026-12-23", adults=2) == {}
    assert route.call_count == 3
    assert len(sleeps) == 2
    assert sleeps[0] < sleeps[1]


@respx.mock
def test_5xx_on_get_gives_up_after_three_attempts(client: BookingsClient) -> None:
    route = respx.get(f"{BASE}/v1/availability").respond(500)
    with pytest.raises(BookingsUnavailableError) as raised:
        client.availability(check_in="2026-12-20", check_out="2026-12-23", adults=2)
    assert route.call_count == 3
    assert raised.value.code == "bookings_unavailable"
    assert raised.value.status_code == 500


@respx.mock
def test_timeout_on_get_is_retried_then_mapped(client: BookingsClient) -> None:
    route = respx.get(f"{BASE}/v1/bookings/HAV-2026-0007").mock(
        side_effect=httpx.ReadTimeout("slow")
    )
    with pytest.raises(BookingsUnavailableError) as raised:
        client.get_booking("HAV-2026-0007", "Carballo")
    assert route.call_count == 3
    assert raised.value.code == "bookings_timeout"


@respx.mock
def test_post_is_never_retried(client: BookingsClient, sleeps: list[float]) -> None:
    route = respx.post(f"{BASE}/v1/bookings/HAV-2026-0007/late-checkout").mock(
        side_effect=httpx.ReadTimeout("slow")
    )
    with pytest.raises(BookingsUnavailableError):
        client.request_late_checkout("HAV-2026-0007", "Carballo", "14:00")
    assert route.call_count == 1
    assert sleeps == []


@respx.mock
def test_post_5xx_is_not_retried(client: BookingsClient) -> None:
    route = respx.post(f"{BASE}/v1/booking-requests").respond(503)
    with pytest.raises(BookingsUnavailableError):
        client.create_booking_request({"check_in": "2026-12-20"}, idempotency_key="k")
    assert route.call_count == 1


@respx.mock
def test_create_booking_request_sends_idempotency_key(client: BookingsClient) -> None:
    body = {"check_in": "2026-12-20", "check_out": "2026-12-23"}
    route = respx.post(f"{BASE}/v1/booking-requests").respond(
        201, json={"booking_id": "HAV-2026-0041", "status": "requested"}
    )
    result = client.create_booking_request(body, idempotency_key="abc123")
    assert result["booking_id"] == "HAV-2026-0041"
    request = route.calls.last.request
    assert request.headers["Idempotency-Key"] == "abc123"
    assert json.loads(request.content) == body


@respx.mock
def test_late_checkout_success(client: BookingsClient) -> None:
    payload = {"booking_id": "HAV-2026-0007", "late_checkout": {"status": "approved"}}
    route = respx.post(f"{BASE}/v1/bookings/HAV-2026-0007/late-checkout").respond(json=payload)
    assert client.request_late_checkout("HAV-2026-0007", "Carballo", "14:00") == payload
    assert json.loads(route.calls.last.request.content) == {
        "last_name": "Carballo",
        "requested_time": "14:00",
    }


@respx.mock
def test_booking_id_is_escaped_in_the_path(client: BookingsClient) -> None:
    route = respx.get(f"{BASE}/v1/bookings/..%2Fadmin").respond(json={})
    client.get_booking("../admin", "x")
    assert route.called


def test_timeout_is_configured() -> None:
    client = BookingsClient(BASE, KEY, timeout=2.5)
    assert client.timeout == 2.5
