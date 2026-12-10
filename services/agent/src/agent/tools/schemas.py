"""Arguments of the tools exposed to the model (docs/spec.md 8.3).

The JSON Schema sent to the model is generated from these models, and every call is validated
against them before it runs. The limits mirror the bookings API (7.1) so that most mistakes
are caught here, with a clear message, before any HTTP request.
"""

from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

RoomType = Literal["STD", "SUP", "FAM", "SUI"]
RatePlan = Literal["room_only", "bed_and_breakfast"]
HandoffCategory = Literal["complaint", "unanswered_question", "booking_issue", "safety", "other"]
Urgency = Literal["low", "medium", "high"]

BOOKING_ID_PATTERN = r"^HAV-\d{4}-\d{4}$"
HHMM_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Stay(ToolArgs):
    check_in: date = Field(description="Arrival date, YYYY-MM-DD.")
    check_out: date = Field(description="Departure date, YYYY-MM-DD.")
    adults: int = Field(ge=1, le=4)
    children: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def _check_out_after_check_in(self) -> Self:
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        return self


class CheckAvailabilityArgs(_Stay):
    room_type: RoomType | None = None
    rate_plan: RatePlan | None = None


class GuestArgs(ToolArgs):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    phone: str | None = Field(default=None, max_length=30)
    language: str = Field(pattern=r"^[a-z]{2}$", description="Guest language: es, en or gl.")


class CreateBookingRequestArgs(_Stay):
    guest: GuestArgs
    room_type: RoomType
    rate_plan: RatePlan = "room_only"
    notes: str | None = Field(default=None, max_length=500)
    accepted_cancellation_policy: bool = Field(
        description="True only if the guest explicitly accepted the cancellation policy."
    )


class BookingLookupArgs(ToolArgs):
    booking_id: str = Field(pattern=BOOKING_ID_PATTERN, description="Booking code, HAV-YYYY-NNNN.")
    last_name: str = Field(min_length=1, max_length=80)


class GetBookingArgs(BookingLookupArgs):
    pass


class RequestLateCheckoutArgs(BookingLookupArgs):
    requested_time: str = Field(pattern=HHMM_PATTERN, description="Departure time, HH:MM.")


class GuestContact(ToolArgs):
    name: str | None = Field(default=None, max_length=120)
    email: str | None = Field(default=None, pattern=EMAIL_PATTERN, max_length=254)
    phone: str | None = Field(default=None, max_length=30)
    room_number: str | None = Field(default=None, max_length=10)


class CreateHandoffArgs(ToolArgs):
    category: HandoffCategory
    urgency: Urgency
    reason: str = Field(min_length=1, max_length=300, description="One line: why reception.")
    summary: str = Field(
        min_length=1, max_length=1000, description="What happened, for reception staff."
    )
    guest_contact: GuestContact | None = Field(
        default=None, description="Only contact details the guest gave in this conversation."
    )
    booking_id: str | None = Field(default=None, pattern=BOOKING_ID_PATTERN)
