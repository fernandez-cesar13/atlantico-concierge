"""FastAPI application of the simulated bookings API (docs/spec.md 7.1, port 8001).

Run with ``uvicorn bookings.main:create_app --factory --port 8001``.
"""

import secrets
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from bookings.availability import search_availability
from bookings.db import connect, is_initialised
from bookings.errors import DomainError
from bookings.facts import HotelFacts, load_facts
from bookings.late_checkout import request_late_checkout
from bookings.models import (
    AvailabilityResponse,
    BookingOut,
    BookingRequestIn,
    BookingRequestOut,
    ErrorBody,
    ErrorCode,
    ErrorResponse,
    HealthResponse,
    LateCheckoutIn,
    LateCheckoutOut,
    RatePlan,
    RoomType,
)
from bookings.reservations import create_booking_request, find_booking, to_booking_out
from bookings.seed import seed_database
from bookings.settings import Settings

API_VERSION = "1.0.0"

ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"model": ErrorResponse, "description": "Missing or wrong X-API-Key"},
    422: {"model": ErrorResponse, "description": "validation_error and rule errors"},
}

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One SQLite connection per request."""
    db = connect(request.app.state.settings.db_path)
    try:
        yield db
    finally:
        db.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def _error_response(error: DomainError) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorBody(code=error.code, message=error.message, details=error.details)
    )
    return JSONResponse(status_code=error.status_code, content=jsonable_encoder(body))


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create and seed the database on first start; an existing database is kept."""
    settings: Settings = app.state.settings
    conn = connect(settings.db_path)
    try:
        if not is_initialised(conn):
            seed_database(conn, load_facts(settings.facts_path))
    finally:
        conn.close()
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    if not settings.api_key:
        raise RuntimeError("BOOKINGS_API_KEY is required to start the bookings API")
    expected_key = settings.api_key
    facts: HotelFacts = load_facts(settings.facts_path)
    clock = settings.clock

    def require_api_key(api_key: Annotated[str | None, Depends(api_key_header)]) -> None:
        if not api_key or not secrets.compare_digest(api_key, expected_key):
            raise DomainError(ErrorCode.UNAUTHORIZED, "missing or invalid X-API-Key header")

    app = FastAPI(
        title="Atlantico Concierge bookings API",
        description="Simulated bookings API of the fictional Hotel Atlantico Vigo.",
        version=API_VERSION,
        lifespan=_lifespan,
    )
    app.state.settings = settings

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, error: DomainError) -> JSONResponse:
        return _error_response(error)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, error: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(item.get("loc", [])), "msg": item.get("msg", ""), "type": item.get("type")}
            for item in error.errors()
        ]
        return _error_response(
            DomainError(ErrorCode.VALIDATION_ERROR, "request is not valid", {"errors": errors})
        )

    @app.get("/health", tags=["health"])
    def health() -> HealthResponse:
        return HealthResponse(today=clock.today())

    v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_api_key)], responses=ERROR_RESPONSES)

    @v1.get("/availability", tags=["availability"])
    def availability(
        conn: Conn,
        check_in: date,
        check_out: date,
        adults: Annotated[int, Query(ge=1, le=4)],
        children: Annotated[int, Query(ge=0, le=3)] = 0,
        room_type: RoomType | None = None,
        rate_plan: RatePlan = RatePlan.ROOM_ONLY,
    ) -> AvailabilityResponse:
        return search_availability(
            conn,
            facts,
            today=clock.today(),
            check_in=check_in,
            check_out=check_out,
            adults=adults,
            children=children,
            room_type=room_type,
            rate_plan=rate_plan,
        )

    @v1.post(
        "/booking-requests",
        status_code=201,
        tags=["bookings"],
        responses={
            200: {"model": BookingRequestOut, "description": "Replay of an Idempotency-Key"},
            409: {"model": ErrorResponse, "description": "no_availability"},
        },
    )
    def booking_requests(
        conn: Conn,
        request: BookingRequestIn,
        response: Response,
        idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
    ) -> BookingRequestOut:
        result, created = create_booking_request(conn, facts, clock, request, idempotency_key)
        if not created:
            response.status_code = 200
        return result

    @v1.get(
        "/bookings/{booking_id}",
        tags=["bookings"],
        responses={404: {"model": ErrorResponse, "description": "booking_not_found"}},
    )
    def get_booking(
        conn: Conn,
        booking_id: str,
        last_name: Annotated[str, Query(min_length=1, max_length=80)],
    ) -> BookingOut:
        return to_booking_out(find_booking(conn, booking_id, last_name))

    @v1.post(
        "/bookings/{booking_id}/late-checkout",
        tags=["bookings"],
        responses={
            404: {"model": ErrorResponse, "description": "booking_not_found"},
            409: {"model": ErrorResponse, "description": "late_checkout_denied"},
        },
    )
    def late_checkout(conn: Conn, booking_id: str, body: LateCheckoutIn) -> LateCheckoutOut:
        return request_late_checkout(conn, facts, booking_id, body.last_name, body.requested_time)

    if settings.test_endpoints_enabled:

        @v1.post("/_test/reset", tags=["testing"], include_in_schema=False)
        def reset(conn: Conn) -> dict[str, object]:
            seed_database(conn, facts)
            count = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
            return {"status": "reset", "bookings": count}

    app.include_router(v1)
    return app
