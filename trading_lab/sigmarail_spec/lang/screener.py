"""Field catalog of the ``screener`` query source: the spine and its sibling tables (ADR 0071).

The spine is ``screener_price_tech_daily``. Sibling tables keyed by ``(ticker, date)`` add
their fields once each passes the point-in-time check of ADR 0071 rule 5; a name on the spine
wins over a sibling's (rule 3). Columns and ClickHouse types come from the generated catalog
(``data/fields.json``). The price basis of each priced column (ADR 0015) is declared here explicitly, from the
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
"""The spine table. Every ``screener`` query reads it."""

SCREENER_SIBLING_TABLES: tuple[str, ...] = ("screener_ownership_daily", "screener_stage_weekly_daily")
"""Sibling tables whose fields are in the catalog, in lookup order (ADR 0071 rules 1 and 5).

Each passed the point-in-time check: a row for a date is known by that session's close.
``screener_ownership_daily`` uses an institutional quarter only 45 days after it ends and an
insider trade only from its filing date; ``screener_stage_weekly_daily`` sees a weekly bar only
from the week's Friday and the market regime from the prior week."""

SCREENER_HELD_OUT: dict[str, str] = {
    "screener_ratings_daily": (
        "Fails the point-in-time check: its fundamental ratings read daily_fundamentals, which uses "
        "an SF1 quarter from the quarter's calendar date, before the filing."
    ),
    "screener_fundamentals_daily": (
        "Fails the point-in-time check: every SF1 field is used from the quarter's calendar date, "
        "before the filing."
    ),
}
"""Sibling tables kept out of the catalog, with the stated difference (ADR 0071 rule 5)."""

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
    # Sibling tables: fractions, slopes and counts.
    "price_vs_sma10w", "price_vs_sma30w", "price_vs_sma50d", "price_vs_sma50w", "sma10w_slope",
    "sma30w_slope", "sma50w_slope", "insider_days_since_open_buy", "insider_open_buys_90d",
    "insider_open_sells_90d",
})
"""Numbers whose names look priced but that are ratios, percentages or ratings (basis ``none``)."""

SCREENER_FLAGS = frozenset({
    "breakout_signal", "price_above_sma20d", "price_above_sma50d", "price_above_sma150d",
    "price_above_sma200d", "sma50d_above_sma150d", "sma50d_above_sma200d", "sma150d_above_sma200d",
    "sma200d_rising_30d", "sma200d_rising_150d", "sma20d_crossover_up", "price_30pct_above_52w_low",
    "price_70pct_above_52w_low", "price_within_25pct_52w_high", "minervini_tt_all_conditions_full",
    "minervini_tt_all_conditions_light", "minervini_tt_all_conditions_enhanced",
    "insider_cluster_buy_flag", "inst_calendardate_complete",
})
"""``UInt8`` columns that are 1/0 flags by name, exposed as true/false."""

SCREENER_STRINGS_AS_TEXT = frozenset({"date"})
"""Columns without a language type, exposed as text. ``date`` is an ISO-8601 session date.

On a sibling table every ``Date`` column is ISO text and every ``Enum8`` column is text with
its labels (ADR 0071 rule 3)."""

SCREENER_EXCLUDED = frozenset({"lastupdated", "build_id"})
"""Storage columns that are not queryable. ``DateTime`` columns are never queryable either."""

PRICED_NAME = re.compile(r"(close|open|high|low|sma\d|ema\d|atr|true_range|price)")
"""Names that suggest a price level; each must be in ``SCREENER_BASIS`` or ``SCREENER_SCALE_FREE``."""


def _bare(ch_type: str) -> str:
    inner = ch_type
    for wrapper in ("Nullable(", "LowCardinality("):
        while inner.startswith(wrapper) and inner.endswith(")"):
            inner = inner[len(wrapper):-1]
    return inner


def clickhouse_result_type(ch_type: str) -> ResultType | None:
    """Language type of a ClickHouse column type, or ``None`` when it has none."""
    inner = _bare(ch_type)
    if inner in ("String",) or inner.startswith("FixedString("):
        return "string"
    if re.fullmatch(r"U?Int\d+|Float\d+|Decimal.*", inner):
        return "number"
    if inner == "Bool":
        return "bool"
    return None


@lru_cache(maxsize=1)
def _fields_doc() -> tuple[dict, ...]:
    doc = json.loads(files("sigmarail_spec").joinpath("data/fields.json").read_text(encoding="utf-8"))
    return tuple(doc.get("fields", []))


def _table_columns(table: str) -> tuple[tuple[str, str, str], ...]:
    rows = [
        (str(f["column"]), str(f["type"]), str(f.get("description") or ""))
        for f in _fields_doc()
        if f.get("table") == table
    ]
    return tuple(sorted(rows))


@lru_cache(maxsize=1)
def screener_columns() -> tuple[tuple[str, str, str], ...]:
    """``(column, clickhouse_type, description)`` of every spine column in the catalog."""
    return _table_columns(SCREENER_TABLE)


@lru_cache(maxsize=1)
def screener_sibling_columns() -> tuple[tuple[str, str, str, str], ...]:
    """``(table, column, clickhouse_type, description)`` of each admitted sibling column.

    A name already on the spine, or on an earlier sibling, is left out: the first table wins.
    """
    seen = {c for c, _, _ in screener_columns()}
    out: list[tuple[str, str, str, str]] = []
    for table in SCREENER_SIBLING_TABLES:
        for column, ch_type, description in _table_columns(table):
            if column in seen:
                continue
            seen.add(column)
            out.append((table, column, ch_type, description))
    return tuple(out)


@lru_cache(maxsize=1)
def screener_field_tables() -> dict[str, str]:
    """``field -> table`` for every field of the ``screener`` source (ADR 0071 rule 2).

    The lowering joins a sibling table, left on ``(ticker, date)``, only when a query reads
    one of its fields.
    """
    tables = {spec.name: SCREENER_TABLE for spec in _catalog_specs(screener_columns())}
    for table, column, ch_type, description in screener_sibling_columns():
        if _sibling_spec(column, ch_type, description) is not None:
            tables[column] = table
    return tables


@lru_cache(maxsize=1)
def screener_text() -> dict[str, tuple[str, str | None, str]]:
    """``column -> (title, unit, definition)`` from each column's entity metadata (#605, ADR 0082 rule 2).

    Spine columns first; a sibling column's text is used only where the spine has no such name.
    """
    out: dict[str, tuple[str, str | None, str]] = {}
    for table in (SCREENER_TABLE, *SCREENER_SIBLING_TABLES):
        for f in _fields_doc():
            if f.get("table") != table or str(f["column"]) in out:
                continue
            meta = f.get("metadata") or {}
            out[str(f["column"])] = (
                str(meta.get("title") or ""), meta.get("unit"), str(meta.get("definition") or ""),
            )
    return out


def _sibling_spec(column: str, ch_type: str, description: str) -> FieldSpec | None:
    """A sibling column's field: dates and enums are text, ``DateTime`` is storage (rule 3)."""
    inner = _bare(ch_type)
    if column in SCREENER_EXCLUDED or inner.startswith("DateTime"):
        return None
    if inner == "Date" or inner.startswith("Enum8("):
        title, unit, definition = screener_text().get(column, ("", None, ""))
        return FieldSpec(
            "row", column, "string", description=description, title=title, unit=unit,
            meaning=definition or description,
        )
    return _spec(column, ch_type, description)


def _catalog_specs(columns: tuple[tuple[str, str, str], ...]) -> list[FieldSpec]:
    return [s for s in (_spec(*c) for c in columns) if s is not None]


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
    """Fields of the ``screener`` source, in the ``row`` namespace: the spine, then its siblings."""
    specs = _catalog_specs(screener_columns())
    for table, column, ch_type, description in screener_sibling_columns():
        spec = _sibling_spec(column, ch_type, description)
        if spec is not None:
            specs.append(spec)
    return FieldCatalog(specs)


__all__ = [
    "PRICED_NAME",
    "SCREENER_BASIS",
    "SCREENER_EXCLUDED",
    "SCREENER_FLAGS",
    "SCREENER_HELD_OUT",
    "SCREENER_SCALE_FREE",
    "SCREENER_SIBLING_TABLES",
    "SCREENER_STRINGS_AS_TEXT",
    "SCREENER_TABLE",
    "clickhouse_result_type",
    "screener_catalog",
    "screener_columns",
    "screener_field_tables",
    "screener_sibling_columns",
    "screener_text",
]
