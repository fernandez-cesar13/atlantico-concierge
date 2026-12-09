"""Acceptance tests for T1.5: docs/openapi_bookings.json matches the application."""

import json
from pathlib import Path

from bookings.openapi_export import OPENAPI_PATH, render_openapi

ROOT = Path(__file__).resolve().parents[3]


def test_exported_openapi_is_up_to_date() -> None:
    assert OPENAPI_PATH == ROOT / "docs" / "openapi_bookings.json"
    assert OPENAPI_PATH.is_file(), "missing docs/openapi_bookings.json: run make openapi"
    current = OPENAPI_PATH.read_text(encoding="utf-8")
    assert current == render_openapi(), (
        "docs/openapi_bookings.json is out of date: run make openapi and commit the result"
    )


def test_openapi_documents_the_contract() -> None:
    schema = json.loads(render_openapi())
    paths = schema["paths"]

    assert set(paths) == {
        "/health",
        "/v1/availability",
        "/v1/booking-requests",
        "/v1/bookings/{booking_id}",
        "/v1/bookings/{booking_id}/late-checkout",
    }
    assert schema["components"]["securitySchemes"]["APIKeyHeader"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
    }
    error_codes = schema["components"]["schemas"]["ErrorCode"]["enum"]
    assert error_codes == [
        "invalid_dates",
        "invalid_party",
        "no_availability",
        "booking_not_found",
        "late_checkout_denied",
        "unauthorized",
        "validation_error",
    ]
    money = schema["components"]["schemas"]["RoomOption"]["properties"]["total_price"]
    assert money["type"] == "number"
