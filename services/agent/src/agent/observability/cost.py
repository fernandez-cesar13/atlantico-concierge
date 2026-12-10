"""Cost of a model call from ``config/pricing.yaml`` (docs/spec.md 5.1 and 18).

Prices are per million tokens and never live in the code. A model missing from the file has
no cost (``None``) rather than a guessed one, and a warning is logged.
"""

import logging
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent.providers.base import Usage

logger = logging.getLogger("agent.observability.cost")

MILLION = Decimal(1_000_000)
COST_DECIMALS = Decimal("0.00000001")


class PricingError(ValueError):
    """The pricing file is missing or invalid."""


class ModelPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    input_per_million: Decimal = Field(ge=0)
    output_per_million: Decimal = Field(ge=0)


class PricingTable(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    checked_on: date
    source: str = ""
    currency: str = "USD"
    models: dict[str, ModelPrice]

    @classmethod
    def load(cls, path: Path) -> "PricingTable":
        try:
            data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
            return cls.model_validate(data)
        except (OSError, yaml.YAMLError, ValidationError) as error:
            raise PricingError(f"invalid pricing file {path}: {error}") from error

    def cost(self, model_id: str, usage: Usage) -> float | None:
        """Cost in ``currency`` of one call, rounded to 8 decimals; None if the model is unknown."""
        price = self.models.get(model_id)
        if price is None:
            logger.warning("pricing.unknown_model model=%s", model_id)
            return None
        total = (
            usage.input_tokens * price.input_per_million
            + usage.output_tokens * price.output_per_million
        ) / MILLION
        return float(total.quantize(COST_DECIMALS))
