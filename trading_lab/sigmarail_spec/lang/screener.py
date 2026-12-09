"""Field catalog of the ``screener`` query source (``screener_price_tech_daily``).

Columns and ClickHouse types come from the generated catalog (``data/fields.json``). The
price basis of each priced column (ADR 0015) is declared here explicitly, from the
transform SQL rather than from column comments, so a comparison across bases is rejected.
Membership measures follow ADR 0020: ``closeunadj`` is raw, ``marketcap`` and
``adv20_dollar`` carry no price basis.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from importlib.resources import files

from .schema import FieldCatalog, FieldSpec
from .values import Basis, ResultType

SCREENER_TABLE = "screener_price_tech_daily"

SCREENER_BASIS: dict[str, Basis] = {
    # As traded (Sharadar SEP/SFP closeunadj via daily_prices).
    "closeunadj": "raw",
    # Split-adjusted OHLC and indicators computed from it in daily_metrics.
    "close": "split_adjusted",
    "open": "split_adjusted",
    "high": "split_adjusted",
    "low": "split_adjusted",
    "sma10d": "split_adjusted",
    "sma20d": "split_adjusted",
    "sma50d": "split_adjusted",
    "sma150d": "split_adjusted",
    "sma200d": "split_adjusted",
    "sma200_lag_30d": "split_adjusted",
    "ema21d": "split_adjusted",
    "ema50d": "split_adjusted",
    "ema30d": "split_adjusted",
    "ema130d": "split_adjusted",
    # max(high) / min(low) windows over split-adjusted high and low (02-schema-daily_metrics.sql).
    "high_5d": "split_adjusted",
    "high_30d": "split_adjusted",
    "high_90d": "split_adjusted",
    "high_52w": "split_adjusted",
    "low_5d": "split_adjusted",
    "low_30d": "split_adjusted",
    "low_90d": "split_adjusted",
    "low_52w": "split_adjusted",
    # Price ranges in split-adjusted dollars.
    "true_range": "split_adjusted",
    "atr_5": "split_adjusted",
    "atr_14": "split_adjusted",
    "atr_21": "split_adjusted",
    # Adjusted for splits and for cash dividends and spinoffs.
    "closeadj": "total_return",
    "openadj": "total_return",
    "highadj": "total_return",
    "lowadj": "total_return",
}
"""Priced screener columns. Every other number has basis ``none``."""

SCREENER_SCALE_FREE = frozenset({
    "atr_14_pct", "price_vs_52w_high", "price_vs_52w_low", "price_vs_sma20", "price_vs_sma50",
    "price_vs_sma150", "price_vs_sma200", "sma10d_trend", "sma20d_trend", "sma50d_trend",
    "sma150d_trend", "sma200d_trend", "sma50d_slope_20d", "sma200d_slope_20d", "stage_slope30_atr",
    "sma10d_rs_rating", "sma21d_rs_rating", "sma50d_rs_rating", "sma200d_rs_rating",
    "vcp_atr_compression_5d_90d",
})
"""Numbers whose names look priced but that are ratios, percentages or ratings (basis ``none``)."""

SCREENER_FLAGS = frozenset({
    "breakout_signal", "price_above_sma20d", "price_above_sma50d", "price_above_sma150d",
    "price_above_sma200d", "sma50d_above_sma150d", "sma50d_above_sma200d", "sma150d_above_sma200d",
    "sma200d_rising_30d", "sma200d_rising_150d", "sma20d_crossover_up", "price_30pct_above_52w_low",
    "price_70pct_above_52w_low", "price_within_25pct_52w_high", "minervini_tt_all_conditions_full",
    "minervini_tt_all_conditions_light", "minervini_tt_all_conditions_enhanced",
})
"""``UInt8`` columns that are 1/0 flags by name, exposed as true/false."""

SCREENER_STRINGS_AS_TEXT = frozenset({"date"})
"""Columns without a language type, exposed as text. ``date`` is an ISO-8601 session date."""

SCREENER_EXCLUDED = frozenset({"lastupdated", "build_id"})
"""Storage columns that are not queryable."""

PRICED_NAME = re.compile(r"(close|open|high|low|sma\d|ema\d|atr|true_range|price)")
"""Names that suggest a price level; each must be in ``SCREENER_BASIS`` or ``SCREENER_SCALE_FREE``."""


def clickhouse_result_type(ch_type: str) -> ResultType | None:
    """Language type of a ClickHouse column type, or ``None`` when it has none."""
    inner = ch_type
    for wrapper in ("Nullable(", "LowCardinality("):
        while inner.startswith(wrapper) and inner.endswith(")"):
            inner = inner[len(wrapper):-1]
    if inner in ("String",) or inner.startswith("FixedString("):
        return "string"
    if re.fullmatch(r"U?Int\d+|Float\d+|Decimal.*", inner):
        return "number"
    if inner == "Bool":
        return "bool"
    return None


@lru_cache(maxsize=1)
def screener_columns() -> tuple[tuple[str, str, str], ...]:
    """``(column, clickhouse_type, description)`` of every screener column in the catalog."""
    doc = json.loads(files("sigmarail_spec").joinpath("data/fields.json").read_text(encoding="utf-8"))
    rows = [
        (str(f["column"]), str(f["type"]), str(f.get("description") or ""))
        for f in doc.get("fields", [])
        if f.get("table") == SCREENER_TABLE
    ]
    return tuple(sorted(rows))


@lru_cache(maxsize=1)
def screener_text() -> dict[str, tuple[str, str | None, str]]:
    """``column -> (title, unit, definition)`` from each column's entity metadata (#605, ADR 0082 rule 2)."""
    doc = json.loads(files("sigmarail_spec").joinpath("data/fields.json").read_text(encoding="utf-8"))
    out: dict[str, tuple[str, str | None, str]] = {}
    for f in doc.get("fields", []):
        if f.get("table") != SCREENER_TABLE:
            continue
        meta = f.get("metadata") or {}
        out[str(f["column"])] = (str(meta.get("title") or ""), meta.get("unit"), str(meta.get("definition") or ""))
    return out


def _spec(column: str, ch_type: str, description: str) -> FieldSpec | None:
    if column in SCREENER_EXCLUDED:
        return None
    title, unit, definition = screener_text().get(column, ("", None, ""))
    # ADR 0082 rule 2: the title is the entity's plain title, the meaning its plain definition;
    # the SQL column comment is the fallback and stays the description.
    text = {"description": description, "title": title, "unit": unit, "meaning": definition or description}
    if column in SCREENER_STRINGS_AS_TEXT:
        return FieldSpec("row", column, "string", **text)
    if column in SCREENER_FLAGS:
        return FieldSpec("row", column, "bool", **text)
    kind = clickhouse_result_type(ch_type)
    if kind is None:
        return None
    if kind == "number":
        return FieldSpec("row", column, "number", SCREENER_BASIS.get(column, "none"), **text)
    if column in SCREENER_BASIS:
        raise ValueError(f"{column}: a price basis is declared for a {kind} column")
    return FieldSpec("row", column, kind, **text)


@lru_cache(maxsize=1)
def screener_catalog() -> FieldCatalog:
    """Fields of the ``screener`` source, in the ``row`` namespace."""
    specs = [s for s in (_spec(*c) for c in screener_columns()) if s is not None]
    return FieldCatalog(specs)


__all__ = [
    "PRICED_NAME",
    "SCREENER_BASIS",
    "SCREENER_EXCLUDED",
    "SCREENER_FLAGS",
    "SCREENER_SCALE_FREE",
    "SCREENER_STRINGS_AS_TEXT",
    "SCREENER_TABLE",
    "clickhouse_result_type",
    "screener_catalog",
    "screener_columns",
    "screener_text",
]
