"""Built-in screen templates run through the universe path as stored (#381)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sigmarail.universe import UniverseRequestError, compile_universe_spec

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "templates" / "screens"
TEMPLATE_PATHS = sorted(TEMPLATES_DIR.glob("*.json"))

# These name fields outside the core datasets (#386). The mark is strict, so the
# test fails once one of them compiles and must leave this set.
NON_CORE_FIELDS = {
    "affordable_growth_compounders",
    "dividend_growth_compounders",
    "fair_value_discount_compounders",
    "garp_minervini_forecast_template",
    "minervini_fundamental_growth",
    "piotroski_undervalued_compounders",
    "strong_growth_technical_setups",
}


def _param(path: Path):
    marks = []
    if path.stem in NON_CORE_FIELDS:
        marks.append(pytest.mark.xfail(raises=UniverseRequestError, strict=True, reason="#386"))
    return pytest.param(path, id=path.stem, marks=marks)


def test_templates_exist() -> None:
    assert len(TEMPLATE_PATHS) >= 25
    assert NON_CORE_FIELDS <= {path.stem for path in TEMPLATE_PATHS}


@pytest.mark.parametrize("path", TEMPLATE_PATHS, ids=lambda path: path.stem)
def test_template_has_no_caller_joins(path: Path) -> None:
    assert "joins" not in json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", [_param(path) for path in TEMPLATE_PATHS])
def test_template_compiles_as_stored(path: Path) -> None:
    compile_universe_spec(json.loads(path.read_text(encoding="utf-8")))
