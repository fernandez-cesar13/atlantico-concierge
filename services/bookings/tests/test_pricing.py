"""Acceptance tests for T1.2: nightly price rules (docs/spec.md 6.1 and 7.1)."""

from datetime import date
from decimal import Decimal

import pytest

from bookings.facts import HotelFacts
from bookings.models import RatePlan, RoomType
from bookings.pricing import Season, price_night, quote_stay, season_for

D = Decimal


@pytest.mark.parametrize(
    ("night", "season"),
    [
        # Low season: 1 Nov to 28 Feb (whole February), except 22 Dec to 6 Jan.
        ("2026-11-30", Season.LOW),
        ("2026-12-20", Season.LOW),
        ("2026-12-21", Season.LOW),
        ("2027-01-07", Season.LOW),
        ("2027-02-02", Season.LOW),
        ("2028-02-29", Season.LOW),
        # High season: 22 Dec to 6 Jan, July and August, Easter (Q-004).
        ("2026-12-22", Season.HIGH),
        ("2026-12-31", Season.HIGH),
        ("2027-01-01", Season.HIGH),
        ("2027-01-06", Season.HIGH),
        ("2027-07-01", Season.HIGH),
        ("2027-08-31", Season.HIGH),
        ("2027-03-21", Season.HIGH),
        ("2027-03-28", Season.HIGH),
        ("2028-04-09", Season.HIGH),
        ("2028-04-16", Season.HIGH),
        # Mid season: everything else, including years without an Easter range.
        ("2027-03-01", Season.MID),
        ("2027-03-20", Season.MID),
        ("2027-03-29", Season.MID),
        ("2027-06-30", Season.MID),
        ("2027-09-01", Season.MID),
        ("2027-10-31", Season.MID),
        ("2029-04-01", Season.MID),
    ],
)
def test_season_per_night(facts: HotelFacts, night: str, season: Season) -> None:
    assert season_for(facts, date.fromisoformat(night)) is season


@pytest.mark.parametrize(
    ("room_type", "night", "expected"),
    [
        # Weekday nights: base x season.
        (RoomType.STD, "2027-02-02", D("85.50")),  # low, Tuesday
        (RoomType.STD, "2027-03-02", D("95.00")),  # mid, Tuesday
        (RoomType.STD, "2027-07-06", D("128.25")),  # high, Tuesday
        (RoomType.SUP, "2027-03-02", D("125.00")),
        (RoomType.FAM, "2027-02-02", D("135.00")),
        (RoomType.SUI, "2027-07-06", D("297.00")),
        # Friday and Saturday nights: +10 %. Sunday is not a weekend night.
        (RoomType.STD, "2027-02-05", D("94.05")),  # low, Friday: 95 x 0.90 x 1.10
        (RoomType.STD, "2027-03-20", D("104.50")),  # mid, Saturday
        (RoomType.STD, "2026-12-26", D("141.08")),  # high, Saturday: 141.075 rounds half up
        (RoomType.SUI, "2026-12-26", D("326.70")),  # 220 x 1.35 x 1.10
        (RoomType.STD, "2026-12-20", D("85.50")),  # low, Sunday
    ],
)
def test_room_only_night_price(
    facts: HotelFacts, room_type: RoomType, night: str, expected: Decimal
) -> None:
    quote = price_night(facts, room_type, RatePlan.ROOM_ONLY, date.fromisoformat(night), 2, 0)
    assert quote.price == expected


@pytest.mark.parametrize(
    ("rate_plan", "adults", "children", "expected"),
    [
        (RatePlan.ROOM_ONLY, 2, 1, D("85.50")),
        (RatePlan.BED_AND_BREAKFAST, 1, 0, D("99.50")),  # 85.50 + 14
        (RatePlan.BED_AND_BREAKFAST, 2, 0, D("113.50")),  # 85.50 + 28
        (RatePlan.BED_AND_BREAKFAST, 2, 1, D("120.50")),  # 85.50 + 28 + 7 (child price)
    ],
)
def test_breakfast_is_added_per_person_and_night(
    facts: HotelFacts, rate_plan: RatePlan, adults: int, children: int, expected: Decimal
) -> None:
    quote = price_night(facts, RoomType.STD, rate_plan, date(2027, 2, 2), adults, children)
    assert quote.price == expected


def test_breakfast_is_not_affected_by_season_or_weekend(facts: HotelFacts) -> None:
    # Saturday in high season: (95 x 1.35 x 1.10) + 28 = 141.075 + 28 = 169.075 -> 169.08.
    quote = price_night(facts, RoomType.STD, RatePlan.BED_AND_BREAKFAST, date(2026, 12, 26), 2, 0)
    assert quote.price == D("169.08")


def test_reference_example_three_nights_std(facts: HotelFacts) -> None:
    """docs/open_questions.md Q-001: 85.50 + 85.50 + 128.25 = 299.25 (not 318.25)."""
    stay = quote_stay(
        facts, RoomType.STD, RatePlan.ROOM_ONLY, date(2026, 12, 20), date(2026, 12, 23), 2, 0
    )

    assert [(n.night.isoformat(), n.season, n.price) for n in stay.nights] == [
        ("2026-12-20", Season.LOW, D("85.50")),
        ("2026-12-21", Season.LOW, D("85.50")),
        ("2026-12-22", Season.HIGH, D("128.25")),
    ]
    assert stay.total == D("299.25")


def test_seeded_demo_booking_total(facts: HotelFacts) -> None:
    """docs/open_questions.md Q-002: (125 x 0.90 + 28) x 3 = 421.50."""
    stay = quote_stay(
        facts,
        RoomType.SUP,
        RatePlan.BED_AND_BREAKFAST,
        date(2026, 12, 15),
        date(2026, 12, 18),
        2,
        0,
    )
    assert stay.total == D("421.50")


def test_check_out_day_is_not_a_night(facts: HotelFacts) -> None:
    stay = quote_stay(
        facts, RoomType.STD, RatePlan.ROOM_ONLY, date(2027, 2, 5), date(2027, 2, 6), 1, 0
    )
    assert [n.night for n in stay.nights] == [date(2027, 2, 5)]
    assert stay.total == D("94.05")
