"""Acceptance tests for T1.3: HTTP contract of the bookings API (docs/spec.md 7.1)."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bookings.main import create_app
from bookings.settings import Clock, Settings

API_KEY = "test-key"
AUTH = {"X-API-Key": API_KEY}

REFERENCE_QUERY = {"check_in": "2026-12-20", "check_out": "2026-12-23", "adults": 2}


def _settings(db_path: Path, env: str = "dev") -> Settings:
    return Settings(api_key=API_KEY, db_path=db_path, env=env, clock=Clock(date(2026, 12, 14)))


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(_settings(db_path))) as test_client:
        yield test_client


def _booking_request(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "guest": {
            "first_name": "Marta",
            "last_name": "Pereira",
            "email": "marta@example.com",
            "phone": "+34600000000",
            "language": "gl",
        },
        "check_in": "2026-12-20",
        "check_out": "2026-12-23",
        "adults": 2,
        "children": 0,
        "room_type": "STD",
        "rate_plan": "room_only",
        "notes": "Llegada tarde, sobre las 22:00",
        "accepted_cancellation_policy": True,
    }
    body.update(overrides)
    return body


def _assert_error(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    error: dict[str, Any] = response.json()["error"]
    assert error["code"] == code
    assert isinstance(error["message"], str)
    assert error["message"]
    assert isinstance(error["details"], dict)
    return error


# --- Health and configuration ---------------------------------------------------------------


def test_health_is_public_and_uses_fixed_clock(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "today": "2026-12-14"}


def test_app_refuses_to_start_without_api_key(db_path: Path) -> None:
    with pytest.raises(RuntimeError, match="BOOKINGS_API_KEY"):
        create_app(Settings(api_key=None, db_path=db_path))


# --- unauthorized ---------------------------------------------------------------------------


PROTECTED = [
    ("GET", "/v1/availability", {"params": REFERENCE_QUERY}),
    ("POST", "/v1/booking-requests", {"json": _booking_request()}),
    ("GET", "/v1/bookings/HAV-2026-0007", {"params": {"last_name": "Carballo"}}),
    (
        "POST",
        "/v1/bookings/HAV-2026-0007/late-checkout",
        {"json": {"last_name": "Carballo", "requested_time": "12:30"}},
    ),
    ("POST", "/v1/_test/reset", {}),
]


@pytest.mark.parametrize(("method", "url", "kwargs"), PROTECTED)
@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}, {"X-API-Key": ""}])
def test_api_key_is_required(
    client: TestClient,
    method: str,
    url: str,
    kwargs: dict[str, Any],
    headers: dict[str, str],
) -> None:
    response = client.request(method, url, headers=headers, **kwargs)
    _assert_error(response, 401, "unauthorized")


# --- GET /v1/availability -------------------------------------------------------------------


def test_availability_reference_example(client: TestClient) -> None:
    response = client.get("/v1/availability", params=REFERENCE_QUERY, headers=AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["nights"] == 3
    assert body["children"] == 0
    assert body["currency"] == "EUR"
    assert body["alternatives"] == []
    std = body["options"][0]
    assert std == {
        "room_type": "STD",
        "name": "Doble Estándar",
        "available_rooms": 39,
        "rate_plan": "room_only",
        "nightly_breakdown": [
            {"date": "2026-12-20", "price": 85.5},
            {"date": "2026-12-21", "price": 85.5},
            {"date": "2026-12-22", "price": 128.25},
        ],
        "total_price": 299.25,
        "taxes_included": True,
        "cancellation": "free_until_48h_before_arrival",
    }


def test_availability_sold_out_type_returns_alternatives(client: TestClient) -> None:
    query = {**REFERENCE_QUERY, "check_in": "2026-12-28", "check_out": "2027-01-04"}
    response = client.get("/v1/availability", params={**query, "room_type": "SUP"}, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["options"] == []
    assert [o["room_type"] for o in response.json()["alternatives"]] == ["STD", "FAM"]


@pytest.mark.parametrize(
    "query",
    [
        {"check_in": "2026-12-20", "check_out": "2026-12-20"},
        {"check_in": "2026-12-20", "check_out": "2027-01-04"},
        {"check_in": "2026-12-13", "check_out": "2026-12-15"},
    ],
)
def test_availability_invalid_dates(client: TestClient, query: dict[str, str]) -> None:
    response = client.get("/v1/availability", params={**query, "adults": 2}, headers=AUTH)
    _assert_error(response, 422, "invalid_dates")


def test_availability_invalid_dates_message(client: TestClient) -> None:
    query = {**REFERENCE_QUERY, "check_out": "2026-12-19"}
    response = client.get("/v1/availability", params=query, headers=AUTH)
    assert response.json() == {
        "error": {
            "code": "invalid_dates",
            "message": "check_out must be after check_in",
            "details": {},
        }
    }


def test_availability_invalid_party(client: TestClient) -> None:
    query = {**REFERENCE_QUERY, "adults": 4, "children": 1}
    response = client.get("/v1/availability", params=query, headers=AUTH)
    _assert_error(response, 422, "invalid_party")


@pytest.mark.parametrize(
    "query",
    [
        {"adults": 0},
        {"adults": 5},
        {"children": 4},
        {"room_type": "XXL"},
        {"rate_plan": "all_inclusive"},
        {"check_in": "20/12/2026"},
    ],
)
def test_availability_validation_error(client: TestClient, query: dict[str, Any]) -> None:
    response = client.get("/v1/availability", params={**REFERENCE_QUERY, **query}, headers=AUTH)
    error = _assert_error(response, 422, "validation_error")
    assert error["details"]["errors"]


def test_availability_missing_parameter_is_validation_error(client: TestClient) -> None:
    response = client.get("/v1/availability", params={"adults": 2}, headers=AUTH)
    _assert_error(response, 422, "validation_error")


# --- POST /v1/booking-requests --------------------------------------------------------------


def test_booking_request_is_created(client: TestClient) -> None:
    response = client.post("/v1/booking-requests", json=_booking_request(), headers=AUTH)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["booking_id"] == "HAV-2026-0041"
    assert body["status"] == "requested"
    assert body["total_price"] == 299.25
    assert body["currency"] == "EUR"
    assert (body["check_in"], body["check_out"]) == ("2026-12-20", "2026-12-23")
    assert (body["room_type"], body["rate_plan"]) == ("STD", "room_only")
    assert "No se ha realizado ningún cobro" in body["message"]
    assert body["created_at"].startswith("2026-12-14T")
    assert body["created_at"].endswith("Z")

    availability = client.get("/v1/availability", params=REFERENCE_QUERY, headers=AUTH).json()
    assert availability["options"][0]["available_rooms"] == 38

    stored = client.get("/v1/bookings/HAV-2026-0041", params={"last_name": "Pereira"}, headers=AUTH)
    assert stored.json()["status"] == "requested"
    assert stored.json()["guest"]["email_masked"] == "m***@example.com"


def test_booking_request_idempotency(client: TestClient) -> None:
    headers = {**AUTH, "Idempotency-Key": "abc-123"}
    first = client.post("/v1/booking-requests", json=_booking_request(), headers=headers)
    replay = client.post("/v1/booking-requests", json=_booking_request(), headers=headers)
    other = client.post(
        "/v1/booking-requests",
        json=_booking_request(),
        headers={**AUTH, "Idempotency-Key": "abc-456"},
    )

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert other.status_code == 201
    assert other.json()["booking_id"] == "HAV-2026-0042"


def test_booking_request_without_key_is_not_deduplicated(client: TestClient) -> None:
    first = client.post("/v1/booking-requests", json=_booking_request(), headers=AUTH)
    second = client.post("/v1/booking-requests", json=_booking_request(), headers=AUTH)
    assert first.json()["booking_id"] != second.json()["booking_id"]


def test_booking_request_no_availability(client: TestClient) -> None:
    body = _booking_request(check_in="2026-12-28", check_out="2027-01-04", room_type="SUI")
    response = client.post("/v1/booking-requests", json=body, headers=AUTH)
    error = _assert_error(response, 409, "no_availability")
    assert error["details"]["alternatives"] == ["STD", "FAM"]


def test_booking_request_invalid_dates(client: TestClient) -> None:
    body = _booking_request(check_in="2026-12-01", check_out="2026-12-03")
    _assert_error(
        client.post("/v1/booking-requests", json=body, headers=AUTH), 422, "invalid_dates"
    )


def test_booking_request_party_that_does_not_fit_the_room(client: TestClient) -> None:
    body = _booking_request(adults=3, room_type="SUP")
    _assert_error(
        client.post("/v1/booking-requests", json=body, headers=AUTH), 422, "invalid_party"
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"accepted_cancellation_policy": False},
        {"guest": {"first_name": "Marta", "last_name": "Pereira", "email": "not-an-email"}},
        {"adults": 0},
        {"room_type": None},
        {"unexpected": "field"},
    ],
)
def test_booking_request_validation_error(client: TestClient, overrides: dict[str, Any]) -> None:
    body = _booking_request(**overrides)
    response = client.post("/v1/booking-requests", json=body, headers=AUTH)
    _assert_error(response, 422, "validation_error")


def test_booking_request_rechecks_availability(client: TestClient, db_path: Path) -> None:
    # Fill every FAM room for one night, then ask for FAM: the create call must refuse it.
    for _ in range(14):
        body = _booking_request(check_in="2027-02-02", check_out="2027-02-03", room_type="FAM")
        assert client.post("/v1/booking-requests", json=body, headers=AUTH).status_code == 201
    body = _booking_request(check_in="2027-02-02", check_out="2027-02-04", room_type="FAM")
    _assert_error(
        client.post("/v1/booking-requests", json=body, headers=AUTH), 409, "no_availability"
    )


# --- GET /v1/bookings/{booking_id} ----------------------------------------------------------


def test_get_booking(client: TestClient) -> None:
    response = client.get(
        "/v1/bookings/HAV-2026-0007", params={"last_name": "Carballo"}, headers=AUTH
    )
    assert response.status_code == 200
    assert response.json() == {
        "booking_id": "HAV-2026-0007",
        "status": "confirmed",
        "guest": {
            "first_name": "Xoel",
            "last_name": "Carballo",
            "email_masked": "x***@example.com",
        },
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "room_type": "SUP",
        "rate_plan": "bed_and_breakfast",
        "adults": 2,
        "children": 0,
        "total_price": 421.5,
        "late_checkout": {
            "requested": False,
            "status": None,
            "requested_time": None,
            "approved_time": None,
            "fee": None,
            "reason": None,
        },
    }


@pytest.mark.parametrize(
    ("booking_id", "last_name"),
    [
        ("HAV-2026-0007", "carballo"),
        ("HAV-2026-0007", "CARBALLO"),
        ("HAV-2026-0007", "  Carballo "),
        ("HAV-2026-0008", "Domínguez"),
        ("HAV-2026-0008", "dominguez"),
        ("HAV-2026-0008", "DOMINGUEZ"),
    ],
)
def test_last_name_ignores_case_and_accents(
    client: TestClient, booking_id: str, last_name: str
) -> None:
    response = client.get(
        f"/v1/bookings/{booking_id}", params={"last_name": last_name}, headers=AUTH
    )
    assert response.status_code == 200
    assert response.json()["booking_id"] == booking_id


def test_unknown_code_and_wrong_last_name_give_identical_404(client: TestClient) -> None:
    unknown = client.get(
        "/v1/bookings/HAV-2026-9999", params={"last_name": "Carballo"}, headers=AUTH
    )
    wrong_name = client.get(
        "/v1/bookings/HAV-2026-0007", params={"last_name": "Pereira"}, headers=AUTH
    )

    _assert_error(unknown, 404, "booking_not_found")
    assert unknown.json() == wrong_name.json()
    assert unknown.status_code == wrong_name.status_code


def test_get_booking_requires_last_name(client: TestClient) -> None:
    response = client.get("/v1/bookings/HAV-2026-0007", headers=AUTH)
    _assert_error(response, 422, "validation_error")


# --- POST /v1/bookings/{booking_id}/late-checkout -------------------------------------------


def _late_checkout(client: TestClient, booking_id: str, last_name: str, time: str) -> Any:
    return client.post(
        f"/v1/bookings/{booking_id}/late-checkout",
        json={"last_name": last_name, "requested_time": time},
        headers=AUTH,
    )


def test_late_checkout_approved_and_recorded(client: TestClient) -> None:
    response = _late_checkout(client, "HAV-2026-0007", "carballo", "14:00")

    assert response.status_code == 200
    assert response.json() == {
        "booking_id": "HAV-2026-0007",
        "late_checkout": {
            "status": "approved",
            "approved_time": "14:00",
            "fee": 25.0,
            "currency": "EUR",
            "reason": None,
        },
    }
    booking = client.get(
        "/v1/bookings/HAV-2026-0007", params={"last_name": "Carballo"}, headers=AUTH
    ).json()
    assert booking["late_checkout"] == {
        "requested": True,
        "status": "approved",
        "requested_time": "14:00",
        "approved_time": "14:00",
        "fee": 25.0,
        "reason": None,
    }


def test_late_checkout_booking_not_found_is_identical(client: TestClient) -> None:
    unknown = _late_checkout(client, "HAV-2026-9999", "Carballo", "12:30")
    wrong_name = _late_checkout(client, "HAV-2026-0007", "Pereira", "12:30")
    _assert_error(unknown, 404, "booking_not_found")
    assert unknown.json() == wrong_name.json()


def test_late_checkout_not_confirmed(client: TestClient) -> None:
    # HAV-2026-0005 (Rial) is still "requested".
    error = _assert_error(
        _late_checkout(client, "HAV-2026-0005", "Rial", "12:30"), 409, "late_checkout_denied"
    )
    assert error["details"] == {"reason": "booking_not_confirmed"}


@pytest.mark.parametrize("time", ["11:59", "16:01", "23:00"])
def test_late_checkout_time_not_allowed(client: TestClient, time: str) -> None:
    error = _assert_error(
        _late_checkout(client, "HAV-2026-0007", "Carballo", time), 422, "late_checkout_denied"
    )
    assert error["details"] == {"reason": "time_not_allowed"}


@pytest.mark.parametrize("time", ["2pm", "14", "24:00", "14:60", ""])
def test_late_checkout_bad_time_format(client: TestClient, time: str) -> None:
    _assert_error(
        _late_checkout(client, "HAV-2026-0007", "Carballo", time), 422, "validation_error"
    )


# --- POST /v1/_test/reset -------------------------------------------------------------------


def test_reset_restores_seed(client: TestClient) -> None:
    created = client.post("/v1/booking-requests", json=_booking_request(), headers=AUTH)
    assert created.status_code == 201

    response = client.post("/v1/_test/reset", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == {"status": "reset", "bookings": 40}
    lookup = client.get("/v1/bookings/HAV-2026-0041", params={"last_name": "Pereira"}, headers=AUTH)
    assert lookup.status_code == 404
    again = client.post("/v1/booking-requests", json=_booking_request(), headers=AUTH)
    assert again.json()["booking_id"] == "HAV-2026-0041"


def test_reset_is_not_available_outside_dev(db_path: Path) -> None:
    with TestClient(create_app(_settings(db_path, env="prod"))) as prod_client:
        response = prod_client.post("/v1/_test/reset", headers=AUTH)
    assert response.status_code == 404


def test_app_seeds_database_only_once(db_path: Path) -> None:
    with TestClient(create_app(_settings(db_path))) as first:
        first.post("/v1/booking-requests", json=_booking_request(), headers=AUTH)
    with TestClient(create_app(_settings(db_path))) as second:
        lookup = second.get(
            "/v1/bookings/HAV-2026-0041", params={"last_name": "Pereira"}, headers=AUTH
        )
    assert lookup.status_code == 200
