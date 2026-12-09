"""Runtime configuration from environment variables and the controllable clock."""

import os
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from bookings.facts import facts_path_from_env

DEFAULT_DB_PATH = Path("bookings.sqlite3")


@dataclass(frozen=True)
class Clock:
    """Real clock, or a fixed date (FIXED_TODAY) with the real time of day."""

    fixed_today: date | None = None

    def today(self) -> date:
        return self.fixed_today or datetime.now(UTC).date()

    def now(self) -> datetime:
        real_now = datetime.now(UTC).replace(microsecond=0)
        if self.fixed_today is None:
            return real_now
        return datetime.combine(self.fixed_today, real_now.timetz())


@dataclass(frozen=True)
class Settings:
    api_key: str | None
    db_path: Path = DEFAULT_DB_PATH
    facts_path: Path = field(default_factory=facts_path_from_env)
    env: str = "prod"
    clock: Clock = Clock()

    @property
    def test_endpoints_enabled(self) -> bool:
        return self.env == "dev"

    @classmethod
    def from_env(cls) -> "Settings":
        fixed_today = os.environ.get("FIXED_TODAY") or None
        return cls(
            api_key=os.environ.get("BOOKINGS_API_KEY") or None,
            db_path=Path(os.environ.get("BOOKINGS_DB_PATH") or DEFAULT_DB_PATH),
            facts_path=facts_path_from_env(),
            env=os.environ.get("ENV", "prod"),
            clock=Clock(date.fromisoformat(fixed_today) if fixed_today else None),
        )
