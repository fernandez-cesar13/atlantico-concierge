"""Availability rules (docs/spec.md 7.1).

- A stay has 1 to 14 nights and cannot start before today: otherwise ``invalid_dates``.
- ``invalid_party`` only when no room type of the hotel can host the party.
- ``available_rooms`` = inventory minus non-cancelled bookings on the most restrictive night.
- With ``room_type``: if that type fits the party and has rooms it is the only option;
  otherwise ``options`` is empty and ``alternatives`` lists the other types that fit and have
  rooms (docs/open_questions.md Q-015).
"""

import sqlite3
from datetime import date

from bookings.errors import DomainError
from bookings.facts import HotelFacts, RoomTypeFacts
from bookings.models import (
    AvailabilityResponse,
    ErrorCode,
    NightPrice,
    RatePlan,
    RoomOption,
    RoomType,
)
from bookings.pricing import quote_stay, stay_nights

MIN_NIGHTS = 1
MAX_NIGHTS = 14


def validate_stay(check_in: date, check_out: date, today: date) -> int:
    """Return the number of nights, or raise ``invalid_dates``."""
    if check_out <= check_in:
        raise DomainError(ErrorCode.INVALID_DATES, "check_out must be after check_in")
    nights = (check_out - check_in).days
    if nights > MAX_NIGHTS:
        raise DomainError(
            ErrorCode.INVALID_DATES,
            f"a stay can have at most {MAX_NIGHTS} nights",
            {"nights": nights, "max_nights": MAX_NIGHTS},
        )
    if check_in < today:
        raise DomainError(
            ErrorCode.INVALID_DATES,
            "check_in cannot be before today",
            {"today": today.isoformat()},
        )
    return nights


def fits(room: RoomTypeFacts, adults: int, children: int) -> bool:
    return (
        1 <= adults <= room.max_adults
        and 0 <= children <= room.max_children
        and adults + children <= room.max_occupancy
    )


def validate_party(facts: HotelFacts, adults: int, children: int) -> None:
    if not any(fits(room, adults, children) for room in facts.rooms.types.values()):
        raise DomainError(
            ErrorCode.INVALID_PARTY,
            "no room type can host this party",
            {"adults": adults, "children": children},
        )


def booked_rooms(conn: sqlite3.Connection, room_type: RoomType, night: date) -> int:
    """Non-cancelled bookings of a room type that occupy the given night."""
    row = conn.execute(
        "SELECT COUNT(*) FROM bookings WHERE room_type = ? AND status != 'cancelled' "
        "AND check_in <= ? AND check_out > ?",
        (room_type.value, night.isoformat(), night.isoformat()),
    ).fetchone()
    return int(row[0])


def inventory(conn: sqlite3.Connection, room_type: RoomType) -> int:
    row = conn.execute(
        "SELECT inventory FROM room_types WHERE code = ?", (room_type.value,)
    ).fetchone()
    return int(row[0]) if row else 0


def available_rooms(
    conn: sqlite3.Connection, room_type: RoomType, check_in: date, check_out: date
) -> int:
    total = inventory(conn, room_type)
    booked = max(booked_rooms(conn, room_type, night) for night in stay_nights(check_in, check_out))
    return max(total - booked, 0)


def occupancy_ratio(conn: sqlite3.Connection, room_type: RoomType, night: date) -> float:
    total = inventory(conn, room_type)
    return booked_rooms(conn, room_type, night) / total if total else 1.0


def _option(
    conn: sqlite3.Connection,
    facts: HotelFacts,
    room_type: RoomType,
    rate_plan: RatePlan,
    check_in: date,
    check_out: date,
    adults: int,
    children: int,
) -> RoomOption | None:
    """Priced option for a room type, or None if it does not fit or has no rooms."""
    room = facts.rooms.types[room_type]
    if not fits(room, adults, children):
        return None
    rooms_left = available_rooms(conn, room_type, check_in, check_out)
    if rooms_left == 0:
        return None
    stay = quote_stay(facts, room_type, rate_plan, check_in, check_out, adults, children)
    return RoomOption(
        room_type=room_type,
        name=room.name,
        available_rooms=rooms_left,
        rate_plan=rate_plan,
        nightly_breakdown=[NightPrice(date=n.night, price=n.price) for n in stay.nights],
        total_price=stay.total,
        taxes_included=True,
        cancellation=facts.cancellation.policy_code,
    )


def search_availability(
    conn: sqlite3.Connection,
    facts: HotelFacts,
    *,
    today: date,
    check_in: date,
    check_out: date,
    adults: int,
    children: int = 0,
    room_type: RoomType | None = None,
    rate_plan: RatePlan = RatePlan.ROOM_ONLY,
) -> AvailabilityResponse:
    nights = validate_stay(check_in, check_out, today)
    validate_party(facts, adults, children)

    priced = {
        code: _option(conn, facts, code, rate_plan, check_in, check_out, adults, children)
        for code in facts.rooms.types
    }
    if room_type is None:
        options = [option for option in priced.values() if option is not None]
        alternatives: list[RoomOption] = []
    elif (requested := priced[room_type]) is not None:
        options, alternatives = [requested], []
    else:
        options = []
        alternatives = [
            option
            for code, option in priced.items()
            if code is not room_type and option is not None
        ]

    return AvailabilityResponse(
        check_in=check_in,
        check_out=check_out,
        nights=nights,
        adults=adults,
        children=children,
        currency=facts.hotel.currency,
        options=options,
        alternatives=alternatives,
    )
