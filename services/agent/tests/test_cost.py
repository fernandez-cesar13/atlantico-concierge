"""T3.5: cost of a turn from config/pricing.yaml (fictitious prices in the tests)."""

from pathlib import Path

import pytest

from agent.observability.cost import PricingError, PricingTable
from agent.providers.base import Usage
from agent.settings import DEFAULT_MODEL_ID, DEFAULT_PRICING_PATH

FICTITIOUS = """\
checked_on: 2026-01-01
source: test
currency: USD
models:
  test-model:
    input_per_million: 2.00
    output_per_million: 10.00
"""


@pytest.fixture
def table(tmp_path: Path) -> PricingTable:
    path = tmp_path / "pricing.yaml"
    path.write_text(FICTITIOUS, encoding="utf-8")
    return PricingTable.load(path)


def test_cost_of_a_turn(table: PricingTable) -> None:
    # 1,500 x 2 / 1M + 60 x 10 / 1M = 0.003 + 0.0006
    assert table.cost("test-model", Usage(input_tokens=1500, output_tokens=60)) == pytest.approx(
        0.0036
    )


def test_zero_tokens_cost_nothing(table: PricingTable) -> None:
    assert table.cost("test-model", Usage()) == 0.0


def test_unknown_model_has_no_cost(table: PricingTable, caplog: pytest.LogCaptureFixture) -> None:
    assert table.cost("other-model", Usage(input_tokens=10, output_tokens=1)) is None
    assert "pricing.unknown_model" in caplog.text


@pytest.mark.parametrize(
    "content",
    [
        "models: {}\n",  # no date
        "checked_on: 2026-01-01\nmodels:\n  m:\n    input_per_million: -1\n"
        "    output_per_million: 1\n",
        "checked_on: 2026-01-01\nmodels:\n  m:\n    input_per_million: 1\n",
    ],
)
def test_invalid_pricing_files_are_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "pricing.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(PricingError):
        PricingTable.load(path)


def test_repository_pricing_covers_the_default_model() -> None:
    table = PricingTable.load(DEFAULT_PRICING_PATH)
    assert DEFAULT_MODEL_ID in table.models
    assert table.cost(DEFAULT_MODEL_ID, Usage(input_tokens=1, output_tokens=1)) is not None
