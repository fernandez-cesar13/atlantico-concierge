"""Deterministic late check-out rule (docs/spec.md 7.1, order from docs/open_questions.md Q-003).

1. Unknown booking or wrong last name: 404 ``booking_not_found``.
2. Status other than ``confirmed``: 409 ``late_checkout_denied``, reason ``booking_not_confirmed``.
3. Before 12:00 or after 16:00: 422 ``late_checkout_denied``, reason ``time_not_allowed``.
4. From 12:00 to 13:00: approved, no fee.
5. From 13:01 to 16:00: approved with the fee if the occupancy of that room type on the night
   of the check-out day is below the threshold (95 %); otherwise denied, ``high_occupancy``.

The decision is stored on the booking; the fee is paid at reception.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal

from bookings.availability import booked_rooms, inventory
from bookings.errors import DomainError
from bookings.facts import HotelFacts, LateCheckoutFacts
from bookings.models import (
    BookingStatus,
    ErrorCode,
    LateCheckoutDecisionOut,
    LateCheckoutOut,
    LateCheckoutStatus,
    RoomType,
)
from bookings.reservations import find_booking

REASON_NOT_CONFIRMED = "booking_not_confirmed"
REASON_TIME_NOT_ALLOWED = "time_not_allowed"
REASON_HIGH_OCCUPANCY = "high_occupancy"


@dataclass(frozen=True)
class LateCheckoutDecision:
    status: LateCheckoutStatus
    approved_time: time | None
    fee: Decimal
    reason: str | None


def decide(
    rules: LateCheckoutFacts,
    status: BookingStatus,
    requested: time,
    booked: int,
    total_rooms: int,
) -> LateCheckoutDecision:
    """Rules 2 to 5 (rule 1 is the lookup). ``booked`` and ``total_rooms`` describe the room
    type on the night that starts on the check-out day."""
    if status is not BookingStatus.CONFIRMED:
        raise DomainError(
            ErrorCode.LATE_CHECKOUT_DENIED,
            "late check-out is only available for confirmed bookings",
            {"reason": REASON_NOT_CONFIRMED},
            status_code=409,
        )
    if not rules.earliest <= requested <= rules.paid_until:
        raise DomainError(
            ErrorCode.LATE_CHECKOUT_DENIED,
            f"late check-out must be between {rules.earliest:%H:%M} and {rules.paid_until:%H:%M}",
            {"reason": REASON_TIME_NOT_ALLOWED},
            status_code=422,
        )
    if requested <= rules.free_until:
        return LateCheckoutDecision(LateCheckoutStatus.APPROVED, requested, Decimal(0), None)
    # Integer comparison avoids float rounding at the threshold: booked / total < 95 %.
    if booked * 100 < rules.occupancy_threshold_percent * total_rooms:
        return LateCheckoutDecision(LateCheckoutStatus.APPROVED, requested, rules.fee, None)
    return LateCheckoutDecision(LateCheckoutStatus.DENIED, None, Decimal(0), REASON_HIGH_OCCUPANCY)


def request_late_checkout(
    conn: sqlite3.Connection,
    facts: HotelFacts,
    booking_id: str,
    last_name: str,
    requested_time: str,
) -> LateCheckoutOut:
    row = find_booking(conn, booking_id, last_name)
    room_type = RoomType(row["room_type"])
    check_out_night = date.fromisoformat(row["check_out"])
    requested = time.fromisoformat(requested_time)

    decision = decide(
        facts.late_checkout,
        BookingStatus(row["status"]),
        requested,
        booked_rooms(conn, room_type, check_out_night),
        inventory(conn, room_type),
    )

    approved_time = f"{decision.approved_time:%H:%M}" if decision.approved_time else None
    with conn:
        conn.execute(
            "UPDATE bookings SET late_checkout_status = ?, late_checkout_requested_time = ?, "
            "late_checkout_approved_time = ?, late_checkout_fee = ?, late_checkout_reason = ? "
            "WHERE booking_id = ?",
            (
                decision.status.value,
                requested_time,
                approved_time,
                str(decision.fee),
                decision.reason,
                row["booking_id"],
            ),
        )
    return LateCheckoutOut(
        booking_id=row["booking_id"],
        late_checkout=LateCheckoutDecisionOut(
            status=decision.status,
            approved_time=approved_time,
            fee=decision.fee,
            currency=facts.hotel.currency,
            reason=decision.reason,
        ),
    )
