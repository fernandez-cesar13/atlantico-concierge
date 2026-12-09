"""Acceptance tests for T1.4: late check-out rule (docs/spec.md 7.1, docs/open_questions.md Q-003).

Every branch of bookings.late_checkout is covered, including the 95 % occupancy threshold.
"""

import sqlite3
from datetime import date, time, timedelta
from decimal import Decimal

import pytest

from bookings.errors import DomainError
from bookings.facts import HotelFacts, LateCheckoutFacts
from bookings.late_checkout import (
    REASON_HIGH_OCCUPANCY,
    REASON_NOT_CONFIRMED,
    REASON_TIME_NOT_ALLOWED,
    decide,
    request_late_checkout,
)
from bookings.models import BookingStatus, ErrorCode, LateCheckoutStatus

LOW_OCCUPANCY = (0, 40)


@pytest.fixture
def rules(facts: HotelFacts) -> LateCheckoutFacts:
    return facts.late_checkout


def _decide(
    rules: LateCheckoutFacts,
    requested: str,
    status: BookingStatus = BookingStatus.CONFIRMED,
    occupancy: tuple[int, int] = LOW_OCCUPANCY,
) -> object:
    return decide(rules, status, time.fromisoformat(requested), *occupancy)


def test_rules_come_from_hotel_facts(rules: LateCheckoutFacts) -> None:
    assert rules.earliest == time(12, 0)
    assert rules.free_until == time(13, 0)
    assert rules.paid_until == time(16, 0)
    assert rules.fee == Decimal("25.00")
    assert rules.occupancy_threshold_percent == 95


# Rule 1: booking not found or wrong last name.


@pytest.mark.parametrize(
    ("booking_id", "last_name"),
    [("HAV-2026-9999", "Carballo"), ("HAV-2026-0007", "Pereira")],
)
def test_rule_1_booking_not_found(
    seeded_conn: sqlite3.Connection, facts: HotelFacts, booking_id: str, last_name: str
) -> None:
    with pytest.raises(DomainError) as error:
        request_late_checkout(seeded_conn, facts, booking_id, last_name, "12:30")
    assert error.value.code is ErrorCode.BOOKING_NOT_FOUND
    assert error.value.status_code == 404


# Rule 2: status other than confirmed. It is checked before the time window.


@pytest.mark.parametrize("status", [BookingStatus.REQUESTED, BookingStatus.CANCELLED])
@pytest.mark.parametrize("requested", ["12:30", "17:00"])
def test_rule_2_booking_not_confirmed(
    rules: LateCheckoutFacts, status: BookingStatus, requested: str
) -> None:
    with pytest.raises(DomainError) as error:
        _decide(rules, requested, status=status)
    assert error.value.code is ErrorCode.LATE_CHECKOUT_DENIED
    assert error.value.status_code == 409
    assert error.value.details == {"reason": REASON_NOT_CONFIRMED}


# Rule 3: before 12:00 or after 16:00, even with low occupancy or a full hotel.


@pytest.mark.parametrize("requested", ["00:00", "08:00", "11:59", "16:01", "18:00", "23:59"])
@pytest.mark.parametrize("occupancy", [LOW_OCCUPANCY, (40, 40)])
def test_rule_3_time_not_allowed(
    rules: LateCheckoutFacts, requested: str, occupancy: tuple[int, int]
) -> None:
    with pytest.raises(DomainError) as error:
        _decide(rules, requested, occupancy=occupancy)
    assert error.value.code is ErrorCode.LATE_CHECKOUT_DENIED
    assert error.value.status_code == 422
    assert error.value.details == {"reason": REASON_TIME_NOT_ALLOWED}


# Rule 4: from 12:00 to 13:00, approved for free whatever the occupancy.


@pytest.mark.parametrize("requested", ["12:00", "12:30", "13:00"])
@pytest.mark.parametrize("occupancy", [LOW_OCCUPANCY, (40, 40)])
def test_rule_4_free_window(
    rules: LateCheckoutFacts, requested: str, occupancy: tuple[int, int]
) -> None:
    decision = decide(rules, BookingStatus.CONFIRMED, time.fromisoformat(requested), *occupancy)
    assert decision.status is LateCheckoutStatus.APPROVED
    assert decision.approved_time == time.fromisoformat(requested)
    assert decision.fee == 0
    assert decision.reason is None


# Rule 5: from 13:01 to 16:00, paid if occupancy is below 95 %, otherwise denied.


@pytest.mark.parametrize("requested", ["13:01", "14:00", "16:00"])
def test_rule_5_paid_window_approved(rules: LateCheckoutFacts, requested: str) -> None:
    decision = decide(rules, BookingStatus.CONFIRMED, time.fromisoformat(requested), 10, 40)
    assert decision.status is LateCheckoutStatus.APPROVED
    assert decision.approved_time == time.fromisoformat(requested)
    assert decision.fee == Decimal("25.00")
    assert decision.reason is None


@pytest.mark.parametrize(
    ("booked", "total", "approved"),
    [
        (37, 40, True),  # 92.5 %
        (38, 40, False),  # exactly 95 %: not below the threshold
        (39, 40, False),
        (40, 40, False),
        (22, 24, True),  # 91.7 %
        (23, 24, False),  # 95.8 %
        (13, 14, True),  # 92.9 %
        (14, 14, False),
        (19, 20, False),  # exactly 95 % with a different inventory
        (18, 20, True),
        (0, 0, False),  # no rooms of that type: never approve
    ],
)
def test_rule_5_occupancy_threshold(
    rules: LateCheckoutFacts, booked: int, total: int, approved: bool
) -> None:
    decision = decide(rules, BookingStatus.CONFIRMED, time(14, 0), booked, total)
    if approved:
        assert decision.status is LateCheckoutStatus.APPROVED
        assert decision.fee == Decimal("25.00")
    else:
        assert decision.status is LateCheckoutStatus.DENIED
        assert decision.approved_time is None
        assert decision.fee == 0
        assert decision.reason == REASON_HIGH_OCCUPANCY


# End to end with the database: occupancy of the night that starts on the check-out day.


def _fill_std(conn: sqlite3.Connection, night: date, rooms: int) -> None:
    with conn:
        for number in range(rooms):
            conn.execute(
                "INSERT INTO bookings (booking_id, status, first_name, last_name, email, "
                "language, check_in, check_out, adults, children, room_type, rate_plan, "
                "total_price, created_at) VALUES (?, 'confirmed', 'Test', 'Guest', "
                "'t@example.com', 'es', ?, ?, 1, 0, 'STD', 'room_only', '0.00', "
                "'2026-12-01T00:00:00Z')",
                (f"T-{number}", night.isoformat(), (night + timedelta(days=1)).isoformat()),
            )


@pytest.mark.parametrize(("rooms", "status"), [(37, "approved"), (38, "denied")])
def test_occupancy_is_read_on_the_check_out_night(
    seeded_conn: sqlite3.Connection, facts: HotelFacts, rooms: int, status: str
) -> None:
    # HAV-2026-0008 (Domínguez, STD) leaves on 19 December; nobody else holds STD that night.
    _fill_std(seeded_conn, date(2026, 12, 19), rooms)

    result = request_late_checkout(seeded_conn, facts, "HAV-2026-0008", "dominguez", "15:30")

    assert result.late_checkout.status.value == status
    stored = seeded_conn.execute(
        "SELECT late_checkout_status, late_checkout_requested_time, late_checkout_reason "
        "FROM bookings WHERE booking_id = 'HAV-2026-0008'"
    ).fetchone()
    assert stored["late_checkout_status"] == status
    assert stored["late_checkout_requested_time"] == "15:30"
    assert stored["late_checkout_reason"] == (None if status == "approved" else "high_occupancy")


def test_rejected_requests_are_not_stored(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    with pytest.raises(DomainError):
        request_late_checkout(seeded_conn, facts, "HAV-2026-0007", "Carballo", "17:00")
    stored = seeded_conn.execute(
        "SELECT late_checkout_status FROM bookings WHERE booking_id = 'HAV-2026-0007'"
    ).fetchone()
    assert stored[0] is None
