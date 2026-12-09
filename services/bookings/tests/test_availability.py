"""Acceptance tests for T1.2: availability rules (docs/spec.md 7.1)."""

import sqlite3
from datetime import date, timedelta

import pytest

from bookings.availability import search_availability
from bookings.errors import DomainError
from bookings.facts import HotelFacts
from bookings.models import AvailabilityResponse, ErrorCode, RatePlan, RoomType

TODAY = date(2026, 12, 14)
# A quiet period with no seeded bookings.
QUIET_IN, QUIET_OUT = date(2027, 2, 2), date(2027, 2, 5)


def _search(
    conn: sqlite3.Connection,
    facts: HotelFacts,
    check_in: date = QUIET_IN,
    check_out: date = QUIET_OUT,
    adults: int = 2,
    children: int = 0,
    room_type: RoomType | None = None,
    rate_plan: RatePlan = RatePlan.ROOM_ONLY,
) -> AvailabilityResponse:
    return search_availability(
        conn,
        facts,
        today=TODAY,
        check_in=check_in,
        check_out=check_out,
        adults=adults,
        children=children,
        room_type=room_type,
        rate_plan=rate_plan,
    )


def _insert_booking(
    conn: sqlite3.Connection,
    booking_id: str,
    room_type: RoomType,
    check_in: date,
    check_out: date,
    status: str = "confirmed",
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO bookings (booking_id, status, first_name, last_name, email, language, "
            "check_in, check_out, adults, children, room_type, rate_plan, total_price, "
            "created_at) VALUES (?, ?, 'Test', 'Guest', 't@example.com', 'es', ?, ?, 1, 0, ?, "
            "'room_only', '0.00', '2026-12-01T00:00:00Z')",
            (booking_id, status, check_in.isoformat(), check_out.isoformat(), room_type.value),
        )


def test_reference_example(seeded_conn: sqlite3.Connection, facts: HotelFacts) -> None:
    result = _search(seeded_conn, facts, date(2026, 12, 20), date(2026, 12, 23))
    std = next(option for option in result.options if option.room_type is RoomType.STD)

    assert result.nights == 3
    assert result.currency == "EUR"
    assert [(n.date.isoformat(), str(n.price)) for n in std.nightly_breakdown] == [
        ("2026-12-20", "85.50"),
        ("2026-12-21", "85.50"),
        ("2026-12-22", "128.25"),
    ]
    assert str(std.total_price) == "299.25"
    assert std.name == "Doble Estándar"
    assert std.taxes_included is True
    assert std.cancellation == "free_until_48h_before_arrival"
    # HAV-2026-0005 (requested) holds one STD room over these nights.
    assert std.available_rooms == 39


@pytest.mark.parametrize(
    ("adults", "children", "expected"),
    [
        (1, 0, ["STD", "SUP", "FAM", "SUI"]),
        (2, 0, ["STD", "SUP", "FAM", "SUI"]),
        (2, 1, ["STD", "SUP", "FAM", "SUI"]),
        (1, 2, ["FAM", "SUI"]),
        (3, 0, ["FAM", "SUI"]),
        (2, 2, ["FAM"]),
        (3, 1, ["FAM"]),
        (4, 0, ["FAM"]),
        (1, 3, ["FAM"]),
    ],
)
def test_room_capacities(
    seeded_conn: sqlite3.Connection,
    facts: HotelFacts,
    adults: int,
    children: int,
    expected: list[str],
) -> None:
    result = _search(seeded_conn, facts, adults=adults, children=children)
    assert [option.room_type.value for option in result.options] == expected


@pytest.mark.parametrize(("adults", "children"), [(4, 1), (4, 3), (3, 2)])
def test_party_that_fits_no_room_is_invalid_party(
    seeded_conn: sqlite3.Connection, facts: HotelFacts, adults: int, children: int
) -> None:
    with pytest.raises(DomainError) as error:
        _search(seeded_conn, facts, adults=adults, children=children)
    assert error.value.code is ErrorCode.INVALID_PARTY


@pytest.mark.parametrize("nights", [1, 14])
def test_night_limits_accepted(
    seeded_conn: sqlite3.Connection, facts: HotelFacts, nights: int
) -> None:
    result = _search(seeded_conn, facts, QUIET_IN, QUIET_IN + timedelta(days=nights))
    assert result.nights == nights
    assert len(result.options[0].nightly_breakdown) == nights


def test_check_in_today_is_accepted(seeded_conn: sqlite3.Connection, facts: HotelFacts) -> None:
    result = _search(seeded_conn, facts, TODAY, TODAY + timedelta(days=1))
    assert result.options


@pytest.mark.parametrize(
    ("check_in", "check_out"),
    [
        (QUIET_IN, QUIET_IN),  # 0 nights
        (QUIET_IN, QUIET_IN - timedelta(days=1)),  # check_out before check_in
        (QUIET_IN, QUIET_IN + timedelta(days=15)),  # 15 nights
        (TODAY - timedelta(days=1), TODAY + timedelta(days=1)),  # check_in in the past
    ],
)
def test_invalid_dates(
    seeded_conn: sqlite3.Connection, facts: HotelFacts, check_in: date, check_out: date
) -> None:
    with pytest.raises(DomainError) as error:
        _search(seeded_conn, facts, check_in, check_out)
    assert error.value.code is ErrorCode.INVALID_DATES


def test_rate_plan_is_applied(seeded_conn: sqlite3.Connection, facts: HotelFacts) -> None:
    result = _search(
        seeded_conn,
        facts,
        adults=2,
        children=1,
        room_type=RoomType.STD,
        rate_plan=RatePlan.BED_AND_BREAKFAST,
    )
    option = result.options[0]
    assert option.rate_plan is RatePlan.BED_AND_BREAKFAST
    # Tue, Wed, Thu in low season: (85.50 + 28 + 7) x 3.
    assert str(option.total_price) == "361.50"


def test_available_rooms_uses_most_restrictive_night(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    _insert_booking(seeded_conn, "T-1", RoomType.FAM, date(2027, 2, 2), date(2027, 2, 3))
    for number in range(2, 5):
        _insert_booking(seeded_conn, f"T-{number}", RoomType.FAM, date(2027, 2, 3), QUIET_OUT)

    result = _search(seeded_conn, facts, room_type=RoomType.FAM)

    assert result.options[0].available_rooms == 14 - 3


def test_cancelled_bookings_do_not_hold_rooms(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    # HAV-2026-0006 is a cancelled SUP booking from 19 to 21 December.
    result = _search(
        seeded_conn, facts, date(2026, 12, 19), date(2026, 12, 21), room_type=RoomType.SUP
    )
    assert result.options[0].available_rooms == 24


def test_bookings_ending_on_check_in_day_do_not_overlap(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    for number in range(14):
        _insert_booking(seeded_conn, f"T-{number}", RoomType.FAM, date(2027, 2, 1), QUIET_IN)
    result = _search(seeded_conn, facts, room_type=RoomType.FAM)
    assert result.options[0].available_rooms == 14


def test_sold_out_room_type_returns_alternatives(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    result = _search(
        seeded_conn, facts, date(2026, 12, 28), date(2027, 1, 4), room_type=RoomType.SUP
    )
    assert result.options == []
    assert [option.room_type.value for option in result.alternatives] == ["STD", "FAM"]


def test_sold_out_on_a_single_night_of_the_stay(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    result = _search(
        seeded_conn, facts, date(2026, 12, 23), date(2026, 12, 29), room_type=RoomType.SUI
    )
    assert result.options == []


def test_search_without_room_type_skips_sold_out_types(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    result = _search(seeded_conn, facts, date(2026, 12, 28), date(2027, 1, 4))
    assert [option.room_type.value for option in result.options] == ["STD", "FAM"]
    assert result.alternatives == []


def test_requested_type_that_does_not_fit_party_offers_alternatives(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    result = _search(seeded_conn, facts, adults=4, room_type=RoomType.STD)
    assert result.options == []
    assert [option.room_type.value for option in result.alternatives] == ["FAM"]


def test_nothing_available_returns_empty_options_and_alternatives(
    seeded_conn: sqlite3.Connection, facts: HotelFacts
) -> None:
    for number in range(14):
        _insert_booking(seeded_conn, f"T-{number}", RoomType.FAM, QUIET_IN, QUIET_OUT)

    result = _search(seeded_conn, facts, adults=4, room_type=RoomType.FAM)

    assert result.options == []
    assert result.alternatives == []
