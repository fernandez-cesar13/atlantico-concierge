"""Nightly price rules (docs/spec.md 6.1 and 7.1, docs/open_questions.md Q-001 and Q-004).

Price of one night = base x season multiplier x weekend surcharge (Friday and Saturday
nights) + breakfast for bed_and_breakfast (adult price per adult, child price per child),
rounded to 2 decimals. The season is decided per night, not per stay.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from bookings.facts import HotelFacts
from bookings.models import RatePlan, RoomType

CENT = Decimal("0.01")


class Season(StrEnum):
    LOW = "low"
    MID = "mid"
    HIGH = "high"


@dataclass(frozen=True)
class NightQuote:
    night: date
    season: Season
    price: Decimal


@dataclass(frozen=True)
class StayQuote:
    nights: list[NightQuote]
    total: Decimal


def round_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def stay_nights(check_in: date, check_out: date) -> list[date]:
    """Nights of a stay: every date from check_in up to the day before check_out."""
    return [check_in + timedelta(days=offset) for offset in range((check_out - check_in).days)]


def season_for(facts: HotelFacts, night: date) -> Season:
    """High season wins over low season; anything else is mid season."""
    seasons = facts.pricing.seasons
    if any(r.contains(night) for r in seasons.high.ranges) or any(
        r.contains(night) for r in seasons.high.easter
    ):
        return Season.HIGH
    if any(r.contains(night) for r in seasons.low.ranges):
        return Season.LOW
    return Season.MID


def season_multiplier(facts: HotelFacts, season: Season) -> Decimal:
    seasons = facts.pricing.seasons
    return {
        Season.LOW: seasons.low.multiplier,
        Season.MID: seasons.mid.multiplier,
        Season.HIGH: seasons.high.multiplier,
    }[season]


def is_weekend_night(facts: HotelFacts, night: date) -> bool:
    return night.weekday() in facts.pricing.weekend_nights


def breakfast_per_night(
    facts: HotelFacts, rate_plan: RatePlan, adults: int, children: int
) -> Decimal:
    """v1 receives no ages, so every child pays the 4 to 12 price (docs/spec.md 7.1)."""
    if rate_plan is not RatePlan.BED_AND_BREAKFAST:
        return Decimal(0)
    return facts.breakfast.adult_price * adults + facts.breakfast.child_price * children


def price_night(
    facts: HotelFacts,
    room_type: RoomType,
    rate_plan: RatePlan,
    night: date,
    adults: int,
    children: int,
) -> NightQuote:
    season = season_for(facts, night)
    room_price = facts.rooms.types[room_type].base_price * season_multiplier(facts, season)
    if is_weekend_night(facts, night):
        room_price *= facts.pricing.weekend_surcharge
    price = round_money(room_price + breakfast_per_night(facts, rate_plan, adults, children))
    return NightQuote(night=night, season=season, price=price)


def quote_stay(
    facts: HotelFacts,
    room_type: RoomType,
    rate_plan: RatePlan,
    check_in: date,
    check_out: date,
    adults: int,
    children: int,
) -> StayQuote:
    """Nightly breakdown and total (sum of the rounded nightly prices)."""
    nights = [
        price_night(facts, room_type, rate_plan, night, adults, children)
        for night in stay_nights(check_in, check_out)
    ]
    return StayQuote(nights=nights, total=sum((n.price for n in nights), Decimal(0)))
