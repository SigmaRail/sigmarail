"""Every Screens catalog field has a plain-words label with its unit (#605).

The column name stays the field's id (ADR 0021); the label is the ``title`` of the
column's entity in its table's sidecar. No database: the catalog is read from the
packaged lineage manifest and sidecars.
"""

from __future__ import annotations

import re

import pytest

from sigmarail import universe
from sigmarail.query import _core_tables, offered_columns
from sigmarail.universe import UNIVERSE_TABLES, field_catalog

# A label is words, then the unit in parentheses.
_LABEL = re.compile(r"^(?P<words>[A-Z0-9].*\S) \((?P<unit>[^()]+)\)$")
# Generated labels looked like "Arq Currentratio" or "mrt roa": a Sharadar dimension prefix.
_RAW_PREFIX = re.compile(r"^(arq|mrq|ary|mry|art|mrt)\b", re.IGNORECASE)
_TEXT_UNITS = {"text", "category", "code", "date", "date and time", "id"}


def _catalog() -> list[dict]:
    return field_catalog()


def test_every_catalog_field_has_a_label_with_a_unit() -> None:
    rows = _catalog()
    assert len(rows) > 300
    problems = []
    for row in rows:
        label = row["label"]
        name = row["name"]
        match = _LABEL.match(label)
        generated = {name, name.replace("_", " "), name.replace("_", " ").title()}
        if match is None or label in generated or _RAW_PREFIX.match(label) or "_" in label:
            problems.append(f"{row['table']}.{name}: {label!r}")
    assert problems == []


def test_labels_keep_source_names_as_ids() -> None:
    """Labels only: names and ids are the lineage manifest's columns, unchanged."""
    tables = _core_tables()
    for row in _catalog():
        column = next(c for c in tables[row["table"]]["columns"] if c["name"] == row["name"])
        assert row["field_id"] == column["id"]
        assert row["name"] in row["field_id"]


def test_every_universe_column_has_an_entity_title() -> None:
    tables = _core_tables()
    for table in UNIVERSE_TABLES:
        titles = universe._field_titles(table)
        missing = [c["name"] for c in offered_columns(tables[table]) if c["name"] not in titles]
        assert missing == [], table


def test_units_match_the_column_type() -> None:
    problems = []
    for row in _catalog():
        unit = _LABEL.match(row["label"]).group("unit")
        column_type = row["type"]
        if "String" in column_type or column_type.startswith(("Enum", "Nullable(Enum")):
            ok = unit in _TEXT_UNITS or unit.startswith(("code", "stage "))
        elif "DateTime" in column_type:
            ok = unit == "date and time"
        elif "Date" in column_type:
            ok = unit == "date"
        elif "Bool" in column_type:
            ok = unit == "yes/no"
        else:
            ok = unit not in {"text", "category", "date", "date and time"}
        if not ok:
            problems.append(f"{row['table']}.{row['name']} {column_type}: {unit!r}")
    assert problems == []


# Scales read from each family's SQL (#393): a family's unit must not drift to another scale.
_UNIT_BY_NAME = [
    (re.compile(r"_(industry|sector)_rank$"), "percentile 0-100"),
    (re.compile(r"^(perf|total_return)_\w+$"), "fraction"),  # close / close_n_ago - 1
    (re.compile(r"^(arq|mrq|ary|mry|art|mrt)_(gross|net|ebitda|ocf_|fcf_)margin$"), "fraction"),
    (re.compile(r"^(arq|mrq|ary|mry|art|mrt)_\w*growth\w*$"), "fraction"),
    (re.compile(r"^(arq|mrq|ary|mry|art|mrt)_(roa|roe|roic)$"), "fraction"),
    (re.compile(r"^sma\d+d_trend$"), "fraction"),  # (close - sma) / sma
    (re.compile(r"^price_vs_(sma\d+|52w_high|52w_low)$"), "percent"),  # close / x * 100
    (re.compile(r"^price_vs_sma\d+[dw]$"), "fraction"),  # stage table: (close - sma) / sma
    (re.compile(r"^(atr_14_pct|inst_shrholders_qoq_pct)$"), "percent"),  # * 100 in the SQL
    (re.compile(r"^rs_rating(_\d+m)?$"), "percentile 0-100"),
    (re.compile(r"^(sma\d+d|ema\d+d|(high|low)_\d+[dw]|atr_\d+|open|high|low|close)$"), "price"),
    (re.compile(r"^avg_vol_\d+d$"), "shares"),
    (re.compile(r"^marketcap$"), "USD millions"),
    (re.compile(r"^(arq|mrq|ary|mry|art|mrt)_(revenue|gp|ebit|ebitda|netinccmn|fcf)$"), "reporting currency"),
]


def test_unit_families_keep_their_scale() -> None:
    problems = []
    checked = 0
    for row in _catalog():
        unit = _LABEL.match(row["label"]).group("unit")
        for pattern, expected in _UNIT_BY_NAME:
            if pattern.search(row["name"]):
                checked += 1
                if unit != expected:
                    problems.append(f"{row['table']}.{row['name']}: {unit!r}, expected {expected!r}")
                break
    assert checked > 150
    assert problems == []


@pytest.mark.parametrize(
    ("table", "name", "label"),
    [
        ("screener_fundamentals_daily", "arq_currentratio", "Current ratio, quarter as reported (ratio)"),
        ("screener_fundamentals_daily", "arq_de", "Debt to equity, quarter as reported (ratio)"),
        ("screener_fundamentals_daily", "mrt_roe", "Return on equity, trailing 12 months, restated (fraction)"),
        ("screener_fundamentals_daily", "arq_eps_growth_yoy", "Diluted EPS growth from a year earlier, quarter as reported (fraction)"),
        (
            "screener_fundamentals_daily",
            "mrq_grossmargin_industry_rank",
            "Gross margin, quarter, restated, rank within industry (percentile 0-100)",
        ),
        ("screener_price_tech_daily", "marketcap", "Market capitalization (USD millions)"),
        ("screener_price_tech_daily", "atr_14_pct", "Average true range, 14 days, as a percent of close (percent)"),
        ("screener_price_tech_daily", "perf_1m", "Price return, 1 month (fraction)"),
        ("screener_price_tech_daily", "price_vs_52w_high", "Close as a percent of the 52-week high (percent)"),
        ("screener_price_tech_daily", "sma50d", "50-day simple moving average (price)"),
        ("screener_price_tech_daily", "avg_vol_50d", "50-day average volume (shares)"),
        ("screener_ownership_daily", "inst_shrholders_qoq_pct", "Institutional holders, change from the prior quarter (percent)"),
        ("screener_stage_weekly_daily", "price_vs_sma30w", "Close distance from the 30-week moving average (fraction)"),
    ],
)
def test_units_follow_the_stored_scale(table: str, name: str, label: str) -> None:
    """Spot checks against each transform's SQL: fractions, percents and money scales differ."""
    by_key = {(row["table"], row["name"]): row["label"] for row in _catalog()}
    assert by_key[(table, name)] == label


def test_label_falls_back_to_the_name_without_a_title(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(universe, "_field_titles", lambda table: {})
    rows = field_catalog()
    assert all(row["label"] == row["name"] for row in rows)
