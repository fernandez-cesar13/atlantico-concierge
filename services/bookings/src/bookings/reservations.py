"""Booking requests and booking lookup (docs/spec.md 7.1)."""

import sqlite3
import unicodedata
from decimal import Decimal

from bookings.availability import available_rooms, fits, search_availability
from bookings.errors import DomainError
from bookings.facts import HotelFacts
from bookings.models import (
    BookingOut,
    BookingRequestIn,
    BookingRequestOut,
    BookingStatus,
    ErrorCode,
    GuestOut,
    LateCheckoutRecord,
    LateCheckoutStatus,
)
from bookings.pricing import quote_stay
from bookings.settings import Clock

ID_PREFIX = "HAV"
REQUEST_MESSAGE = (
    "Solicitud registrada. Recepción la confirmará por email en un máximo de 24 horas. "
    "No se ha realizado ningún cobro."
)
# Same message for an unknown code and a wrong last name, so codes cannot be enumerated.
NOT_FOUND_MESSAGE = "No booking matches this code and last name"


def normalize_name(name: str) -> str:
    """Case-, accent- and surrounding-space-insensitive form of a name."""
    decomposed = unicodedata.normalize("NFKD", name.strip())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def booking_not_found() -> DomainError:
    return DomainError(ErrorCode.BOOKING_NOT_FOUND, NOT_FOUND_MESSAGE)


def find_booking(conn: sqlite3.Connection, booking_id: str, last_name: str) -> sqlite3.Row:
    """Booking row if the code exists and the last name matches; otherwise 404."""
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM bookings WHERE booking_id = ?", (booking_id,)
    ).fetchone()
    if row is None or normalize_name(row["last_name"]) != normalize_name(last_name):
        raise booking_not_found()
    return row


def to_booking_out(row: sqlite3.Row) -> BookingOut:
    late_status = row["late_checkout_status"]
    late_fee = row["late_checkout_fee"]
    return BookingOut(
        booking_id=row["booking_id"],
        status=BookingStatus(row["status"]),
        guest=GuestOut(
            first_name=row["first_name"],
            last_name=row["last_name"],
            email_masked=mask_email(row["email"]),
        ),
        check_in=row["check_in"],
        check_out=row["check_out"],
        room_type=row["room_type"],
        rate_plan=row["rate_plan"],
        adults=row["adults"],
        children=row["children"],
        total_price=Decimal(row["total_price"]),
        late_checkout=LateCheckoutRecord(
            requested=late_status is not None,
            status=LateCheckoutStatus(late_status) if late_status else None,
            requested_time=row["late_checkout_requested_time"],
            approved_time=row["late_checkout_approved_time"],
            fee=Decimal(late_fee) if late_fee is not None else None,
            reason=row["late_checkout_reason"],
        ),
    )


def _next_booking_id(conn: sqlite3.Connection, year: int) -> str:
    row = conn.execute(
        "SELECT MAX(CAST(substr(booking_id, 10) AS INTEGER)) FROM bookings WHERE booking_id LIKE ?",
        (f"{ID_PREFIX}-____-%",),
    ).fetchone()
    return f"{ID_PREFIX}-{year}-{(row[0] or 0) + 1:04d}"


def _stored_response(conn: sqlite3.Connection, key: str) -> BookingRequestOut | None:
    row = conn.execute(
        "SELECT response_json FROM idempotency_keys WHERE key = ?", (key,)
    ).fetchone()
    return BookingRequestOut.model_validate_json(row[0]) if row else None


def _check_bookable(
    conn: sqlite3.Connection, facts: HotelFacts, request: BookingRequestIn, clock: Clock
) -> None:
    """Validate dates, party and availability again at creation time."""
    search = search_availability(
        conn,
        facts,
        today=clock.today(),
        check_in=request.check_in,
        check_out=request.check_out,
        adults=request.adults,
        children=request.children,
        room_type=request.room_type,
        rate_plan=request.rate_plan,
    )
    if not fits(facts.rooms.types[request.room_type], request.adults, request.children):
        raise DomainError(
            ErrorCode.INVALID_PARTY,
            f"room type {request.room_type.value} cannot host this party",
            {"room_type": request.room_type.value},
        )
    if available_rooms(conn, request.room_type, request.check_in, request.check_out) == 0:
        raise DomainError(
            ErrorCode.NO_AVAILABILITY,
            f"no {request.room_type.value} rooms are available for these dates",
            {"alternatives": [option.room_type.value for option in search.alternatives]},
        )


def create_booking_request(
    conn: sqlite3.Connection,
    facts: HotelFacts,
    clock: Clock,
    request: BookingRequestIn,
    idempotency_key: str | None = None,
) -> tuple[BookingRequestOut, bool]:
    """Create a booking request. Returns the response and whether it was created now.

    The availability check and the insert run in one ``BEGIN IMMEDIATE`` transaction, so two
    concurrent requests cannot take the last room twice. A repeated ``Idempotency-Key``
    returns the stored response without creating anything.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        if idempotency_key and (stored := _stored_response(conn, idempotency_key)):
            conn.rollback()
            return stored, False

        _check_bookable(conn, facts, request, clock)
        stay = quote_stay(
            facts,
            request.room_type,
            request.rate_plan,
            request.check_in,
            request.check_out,
            request.adults,
            request.children,
        )
        created_at = clock.now()
        response = BookingRequestOut(
            booking_id=_next_booking_id(conn, clock.today().year),
            status=BookingStatus.REQUESTED,
            total_price=stay.total,
            currency=facts.hotel.currency,
            check_in=request.check_in,
            check_out=request.check_out,
            room_type=request.room_type,
            rate_plan=request.rate_plan,
            message=REQUEST_MESSAGE,
            created_at=created_at,
        )
        guest = request.guest
        conn.execute(
            "INSERT INTO bookings (booking_id, status, first_name, last_name, email, phone, "
            "language, check_in, check_out, adults, children, room_type, rate_plan, notes, "
            "total_price, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                response.booking_id,
                response.status.value,
                guest.first_name,
                guest.last_name,
                guest.email,
                guest.phone,
                guest.language,
                request.check_in.isoformat(),
                request.check_out.isoformat(),
                request.adults,
                request.children,
                request.room_type.value,
                request.rate_plan.value,
                request.notes,
                str(stay.total),
                created_at.isoformat().replace("+00:00", "Z"),
            ),
        )
        if idempotency_key:
            conn.execute(
                "INSERT INTO idempotency_keys (key, booking_id, response_json) VALUES (?, ?, ?)",
                (idempotency_key, response.booking_id, response.model_dump_json()),
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return response, True
