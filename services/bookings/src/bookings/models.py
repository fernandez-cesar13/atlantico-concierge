"""Domain enums and Pydantic models of the bookings API contract (docs/spec.md 7.1)."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, field_validator

# Money travels as a JSON number (318.25), but is computed with Decimal.
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

HHMM_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"


class RoomType(StrEnum):
    STD = "STD"
    SUP = "SUP"
    FAM = "FAM"
    SUI = "SUI"


class RatePlan(StrEnum):
    ROOM_ONLY = "room_only"
    BED_AND_BREAKFAST = "bed_and_breakfast"


class BookingStatus(StrEnum):
    REQUESTED = "requested"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


class LateCheckoutStatus(StrEnum):
    APPROVED = "approved"
    DENIED = "denied"


class ErrorCode(StrEnum):
    INVALID_DATES = "invalid_dates"
    INVALID_PARTY = "invalid_party"
    NO_AVAILABILITY = "no_availability"
    BOOKING_NOT_FOUND = "booking_not_found"
    LATE_CHECKOUT_DENIED = "late_checkout_denied"
    UNAUTHORIZED = "unauthorized"
    VALIDATION_ERROR = "validation_error"


class _ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Errors -------------------------------------------------------------------------------


class ErrorBody(_ApiModel):
    code: ErrorCode
    message: str
    details: dict[str, Any] = {}


class ErrorResponse(_ApiModel):
    error: ErrorBody


# --- Health ---------------------------------------------------------------------------------


class HealthResponse(_ApiModel):
    status: Literal["ok"] = "ok"
    today: date


# --- Availability ---------------------------------------------------------------------------


class NightPrice(_ApiModel):
    date: date
    price: Money


class RoomOption(_ApiModel):
    room_type: RoomType
    name: str
    available_rooms: int
    rate_plan: RatePlan
    nightly_breakdown: list[NightPrice]
    total_price: Money
    taxes_included: bool = True
    cancellation: str


class AvailabilityResponse(_ApiModel):
    check_in: date
    check_out: date
    nights: int
    adults: int
    children: int
    currency: str
    options: list[RoomOption]
    alternatives: list[RoomOption] = []


# --- Booking requests -----------------------------------------------------------------------


class GuestIn(_ApiModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=30)
    language: str = Field(default="es", pattern=r"^[a-z]{2}$")


class BookingRequestIn(_ApiModel):
    guest: GuestIn
    check_in: date
    check_out: date
    adults: int = Field(ge=1, le=4)
    children: int = Field(default=0, ge=0, le=3)
    room_type: RoomType
    rate_plan: RatePlan = RatePlan.ROOM_ONLY
    notes: str | None = Field(default=None, max_length=500)
    accepted_cancellation_policy: bool

    @field_validator("accepted_cancellation_policy")
    @classmethod
    def _policy_must_be_accepted(cls, value: bool) -> bool:
        if not value:
            raise ValueError("the cancellation policy must be accepted")
        return value


class BookingRequestOut(_ApiModel):
    booking_id: str
    status: BookingStatus
    total_price: Money
    currency: str
    check_in: date
    check_out: date
    room_type: RoomType
    rate_plan: RatePlan
    message: str
    created_at: datetime


# --- Booking lookup -------------------------------------------------------------------------


class GuestOut(_ApiModel):
    first_name: str
    last_name: str
    email_masked: str


class LateCheckoutRecord(_ApiModel):
    requested: bool
    status: LateCheckoutStatus | None = None
    requested_time: str | None = None
    approved_time: str | None = None
    fee: Money | None = None
    reason: str | None = None


class BookingOut(_ApiModel):
    booking_id: str
    status: BookingStatus
    guest: GuestOut
    check_in: date
    check_out: date
    room_type: RoomType
    rate_plan: RatePlan
    adults: int
    children: int
    total_price: Money
    late_checkout: LateCheckoutRecord


# --- Late check-out -------------------------------------------------------------------------


class LateCheckoutIn(_ApiModel):
    last_name: str = Field(min_length=1, max_length=80)
    requested_time: str = Field(pattern=HHMM_PATTERN, examples=["14:00"])


class LateCheckoutDecisionOut(_ApiModel):
    status: LateCheckoutStatus
    approved_time: str | None
    fee: Money
    currency: str
    reason: str | None


class LateCheckoutOut(_ApiModel):
    booking_id: str
    late_checkout: LateCheckoutDecisionOut
