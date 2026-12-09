"""Typed loader for data/hotel_facts.yaml, the single source of truth for prices and rules."""

import os
from datetime import date, time
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from bookings.models import RoomType

# services/bookings/src/bookings/facts.py -> repository root is four levels up.
DEFAULT_FACTS_PATH = Path(__file__).resolve().parents[4] / "data" / "hotel_facts.yaml"


class _Facts(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class RoomTypeFacts(_Facts):
    name: str
    inventory: int = Field(ge=0)
    base_price: Decimal
    max_adults: int = Field(ge=1)
    max_children: int = Field(ge=0)
    max_occupancy: int = Field(ge=1)


class RoomsFacts(_Facts):
    total: int
    types: dict[RoomType, RoomTypeFacts]


class MonthDayRange(_Facts):
    """Inclusive range of nights given as MM-DD strings, valid for any year."""

    start: str = Field(alias="from", pattern=r"^\d{2}-\d{2}$")
    end: str = Field(alias="to", pattern=r"^\d{2}-\d{2}$")

    def contains(self, night: date) -> bool:
        key = (night.month, night.day)
        start = tuple(int(part) for part in self.start.split("-"))
        end = tuple(int(part) for part in self.end.split("-"))
        return start <= key <= end


class DateRange(_Facts):
    first_night: date
    last_night: date

    def contains(self, night: date) -> bool:
        return self.first_night <= night <= self.last_night


class SeasonFacts(_Facts):
    multiplier: Decimal
    ranges: list[MonthDayRange] = []


class HighSeasonFacts(SeasonFacts):
    easter: list[DateRange] = []


class SeasonsFacts(_Facts):
    low: SeasonFacts
    high: HighSeasonFacts
    mid: SeasonFacts


class PricingFacts(_Facts):
    weekend_surcharge: Decimal
    weekend_nights: list[int]
    seasons: SeasonsFacts


class BreakfastFacts(_Facts):
    adult_price: Decimal
    child_price: Decimal


class CancellationFacts(_Facts):
    policy_code: str


class LateCheckoutFacts(_Facts):
    earliest: time
    free_until: time
    paid_until: time
    fee: Decimal
    occupancy_threshold_percent: Decimal


class HotelInfo(_Facts):
    name: str
    currency: str


class HotelFacts(_Facts):
    hotel: HotelInfo
    rooms: RoomsFacts
    pricing: PricingFacts
    breakfast: BreakfastFacts
    cancellation: CancellationFacts
    late_checkout: LateCheckoutFacts


def facts_path_from_env() -> Path:
    return Path(os.environ.get("HOTEL_FACTS_PATH") or DEFAULT_FACTS_PATH)


@lru_cache(maxsize=4)
def load_facts(path: Path | None = None) -> HotelFacts:
    """Load and validate the hotel facts file (cached per path)."""
    source = path or facts_path_from_env()
    with source.open(encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    return HotelFacts.model_validate(raw)
