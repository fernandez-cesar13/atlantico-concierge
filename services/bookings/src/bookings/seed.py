"""Deterministic seed of the bookings database (docs/spec.md 6.4).

Run with ``python -m bookings.seed``. Running it again drops every table and rebuilds the
same state: fixed dates around FIXED_TODAY (2026-12-14), a fixed random seed and totals
computed with ``bookings.pricing`` (docs/open_questions.md Q-002).

Layout of the 40 bookings:
- HAV-2026-0001 to 0008: hand-written cases, three of them documented for the demo.
- HAV-2026-0009 to 0040: every SUP (24) and SUI (8) room booked over the nights from
  2026-12-28 to 2027-01-03, the sold-out week used to test "no availability".
"""

import random
import sqlite3
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from bookings.db import connect, recreate_schema
from bookings.facts import HotelFacts, load_facts
from bookings.models import BookingStatus, RatePlan, RoomType
from bookings.pricing import quote_stay
from bookings.settings import Settings

RANDOM_SEED = 20261214
SOLD_OUT_CHECK_IN = date(2026, 12, 28)
SOLD_OUT_CHECK_OUT = date(2027, 1, 4)

FIRST_NAMES = (
    "Uxía", "Brais", "Iria", "Antón", "Noa", "Martiño", "Sabela", "Iago",
    "Lucía", "Hugo", "Carme", "Xurxo", "Alba", "Roi", "Laura", "Pablo",
)  # fmt: skip
LAST_NAMES = (
    "Pereira", "Otero", "Vázquez", "Varela", "Lorenzo", "Rey", "Fraga", "Barreiro",
    "Seoane", "Mosquera", "Piñeiro", "Ferreiro", "Bouzas", "Cid", "Gómez", "Rivas",
)  # fmt: skip


@dataclass(frozen=True)
class SeedBooking:
    first_name: str
    last_name: str
    status: BookingStatus
    room_type: RoomType
    rate_plan: RatePlan
    check_in: date
    check_out: date
    adults: int
    children: int
    created_at: datetime
    language: str = "es"
    notes: str | None = None


def _ascii(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def email_for(first_name: str, last_name: str) -> str:
    return f"{_ascii(first_name)}.{_ascii(last_name)}@example.com"


def _hand_written() -> list[SeedBooking]:
    def booking(
        first: str,
        last: str,
        status: BookingStatus,
        room: RoomType,
        plan: RatePlan,
        stay: tuple[str, str],
        party: tuple[int, int],
        language: str = "es",
        notes: str | None = None,
    ) -> SeedBooking:
        check_in = date.fromisoformat(stay[0])
        return SeedBooking(
            first_name=first,
            last_name=last,
            status=status,
            room_type=room,
            rate_plan=plan,
            check_in=check_in,
            check_out=date.fromisoformat(stay[1]),
            adults=party[0],
            children=party[1],
            created_at=datetime(2026, 11, 20, 9, 30) + timedelta(days=check_in.day % 7),
            language=language,
            notes=notes,
        )

    confirmed, requested, cancelled = (
        BookingStatus.CONFIRMED,
        BookingStatus.REQUESTED,
        BookingStatus.CANCELLED,
    )
    ro, bb = RatePlan.ROOM_ONLY, RatePlan.BED_AND_BREAKFAST
    return [
        booking(
            "Anxo", "Iglesias", confirmed, RoomType.STD, ro, ("2026-12-10", "2026-12-13"), (2, 0)
        ),
        booking(
            "Rosa", "Novoa", confirmed, RoomType.FAM, bb, ("2026-12-12", "2026-12-16"), (2, 2), "gl"
        ),
        booking(
            "Tom", "Walsh", confirmed, RoomType.STD, ro, ("2026-12-14", "2026-12-15"), (1, 0), "en"
        ),
        booking("Elena", "Lago", confirmed, RoomType.SUI, bb, ("2026-12-18", "2026-12-21"), (2, 0)),
        booking(
            "Marcos",
            "Rial",
            requested,
            RoomType.STD,
            ro,
            ("2026-12-20", "2026-12-23"),
            (2, 0),
            notes="Llegada tarde, sobre las 22:00",
        ),
        booking(
            "Paula", "Castro", cancelled, RoomType.SUP, ro, ("2026-12-19", "2026-12-21"), (2, 1)
        ),
        booking(
            "Xoel",
            "Carballo",
            confirmed,
            RoomType.SUP,
            bb,
            ("2026-12-15", "2026-12-18"),
            (2, 0),
            "gl",
        ),
        booking(
            "Antía", "Domínguez", confirmed, RoomType.STD, bb, ("2026-12-16", "2026-12-19"), (2, 0)
        ),
    ]


def _sold_out_week(facts: HotelFacts, rng: random.Random) -> list[SeedBooking]:
    rooms = [RoomType.SUP] * facts.rooms.types[RoomType.SUP].inventory + [
        RoomType.SUI
    ] * facts.rooms.types[RoomType.SUI].inventory
    rng.shuffle(rooms)
    bookings = []
    for room in rooms:
        capacity = facts.rooms.types[room]
        adults = rng.randint(1, min(capacity.max_adults, 3))
        children = rng.randint(0, min(capacity.max_children, capacity.max_occupancy - adults))
        bookings.append(
            SeedBooking(
                first_name=rng.choice(FIRST_NAMES),
                last_name=rng.choice(LAST_NAMES),
                status=BookingStatus.CONFIRMED,
                room_type=room,
                rate_plan=rng.choice(list(RatePlan)),
                check_in=SOLD_OUT_CHECK_IN - timedelta(days=rng.randint(0, 2)),
                check_out=SOLD_OUT_CHECK_OUT + timedelta(days=rng.randint(0, 2)),
                adults=adults,
                children=children,
                created_at=datetime(2026, 11, 1, 8, 0)
                + timedelta(days=rng.randint(0, 29), minutes=rng.randint(0, 720)),
                language=rng.choice(["es", "es", "gl", "en"]),
            )
        )
    return bookings


def build_seed_bookings(facts: HotelFacts) -> list[SeedBooking]:
    rng = random.Random(RANDOM_SEED)  # noqa: S311 - deterministic test data, not security
    return _hand_written() + _sold_out_week(facts, rng)


def seed_database(conn: sqlite3.Connection, facts: HotelFacts) -> None:
    """Rebuild the schema and insert the inventory and the 40 seed bookings."""
    recreate_schema(conn)
    with conn:
        conn.executemany(
            "INSERT INTO room_types (code, name, inventory) VALUES (?, ?, ?)",
            [(code.value, room.name, room.inventory) for code, room in facts.rooms.types.items()],
        )
        for number, seed in enumerate(build_seed_bookings(facts), start=1):
            stay = quote_stay(
                facts,
                seed.room_type,
                seed.rate_plan,
                seed.check_in,
                seed.check_out,
                seed.adults,
                seed.children,
            )
            conn.execute(
                "INSERT INTO bookings (booking_id, status, first_name, last_name, email, phone, "
                "language, check_in, check_out, adults, children, room_type, rate_plan, notes, "
                "total_price, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"HAV-2026-{number:04d}",
                    seed.status.value,
                    seed.first_name,
                    seed.last_name,
                    email_for(seed.first_name, seed.last_name),
                    f"+3460000{number:04d}",
                    seed.language,
                    seed.check_in.isoformat(),
                    seed.check_out.isoformat(),
                    seed.adults,
                    seed.children,
                    seed.room_type.value,
                    seed.rate_plan.value,
                    seed.notes,
                    str(stay.total),
                    seed.created_at.isoformat() + "Z",
                ),
            )


def main() -> None:
    settings = Settings.from_env()
    conn = connect(settings.db_path)
    try:
        seed_database(conn, load_facts(settings.facts_path))
        count = conn.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]
    finally:
        conn.close()
    print(f"Seeded {count} bookings into {settings.db_path}")


if __name__ == "__main__":
    main()
