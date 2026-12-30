"""Field catalog of the ``screener`` query source: the spine and its sibling tables (ADR 0071).

The spine is ``screener_price_tech_daily``. Sibling tables keyed by ``(ticker, date)`` add their
columns one by one, each when its lineage passes ADR 0071 rule 5's point-in-time check
(:mod:`.point_in_time`); a name on the spine wins over a sibling's (rule 3). Columns and ClickHouse
types come from the generated catalog (``data/fields.json``). The price basis of each priced column
(ADR 0015) is declared here explicitly, from the transform SQL rather than from column comments, so
a comparison across bases is rejected.
Membership measures follow ADR 0020: ``closeunadj`` is raw, ``marketcap`` and
``adv20_dollar`` carry no price basis.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from importlib.resources import files

from .point_in_time import ColumnVerdict, column_verdict, shipped_transforms
from .schema import FieldCatalog, FieldSpec
from .values import Basis, ResultType

SCREENER_TABLE = "screener_price_tech_daily"
"""The spine table. Every ``screener`` query reads it."""

SCREENER_SIBLING_TABLES: tuple[str, ...] = (
    "screener_ratings_daily", "screener_fundamentals_daily", "screener_ownership_daily", "screener_stage_weekly_daily",
)
"""Sibling tables with one row for a stock and session, in lookup order (ADR 0071 rule 1). Their columns join
the catalog one by one, each when its lineage passes the point-in-time check (rule 5,
:mod:`sigmarail_spec.lang.point_in_time`)."""

SCREENER_TABLE_PREFIXES: dict[str, str] = {
    "px": SCREENER_TABLE,
    "fd": "screener_fundamentals_daily",
    "rt": "screener_ratings_daily",
    "st": "screener_stage_weekly_daily",
    "ow": "screener_ownership_daily",
}
"""Text prefix of each source table (ADR 0107 rule 9). Spelling only: ``px.close`` is
``ref{ns: "row", field: "close"}`` in the tree. The one copy of this map; SigmaRail core reads it."""

SCREENER_NOT_JOINED: tuple[str, ...] = ("screener_forecast_models_daily",)
"""Tables the screener source does not join (ADR 0071 rule 6). The forecast models' key includes
``model_type``, so joining it would pick a model for the author."""

SCREENER_CORE_TABLE = "screener_core_daily"
"""The component whose rows the others are joined to (#1682)."""

SCREENER_COMPONENTS: dict[str, tuple[str, ...]] = {
    # Labels, the traded close, returns, stage and ranks. Its rows are the stocks and dates that exist.
    SCREENER_CORE_TABLE: (
        "company_name", "sector", "exchange", "currency", "category", "security_type", "marketcap",
        "famaindustry", "sicsector", "sicindustry", "classification_pit", "sma10d_trend", "sma20d_trend",
        "sma50d_trend", "sma150d_trend", "sma200d_trend", "sma50d_slope_20d", "sma200d_slope_20d",
        "perf_5d", "perf_10d", "perf_1m", "perf_3m", "perf_6m", "perf_1y", "price_vs_sma50",
        "price_vs_sma150", "price_vs_sma200", "price_vs_sma20", "sma200d_rising_30d", "sma200d_rising_150d",
        "sma20d_crossover_up", "price_above_sma20d", "price_above_sma50d", "price_above_sma150d",
        "price_above_sma200d", "sma50d_above_sma150d", "sma50d_above_sma200d", "sma150d_above_sma200d",
        "stage_code", "stage_duration", "rs_rating", "rs_rating_1m", "rs_rating_3m", "rs_rating_6m",
        "rs_rating_12m", "sma10d_rs_rating", "sma21d_rs_rating", "sma50d_rs_rating", "sma200d_rs_rating",
        "avg_rs_rating", "industry_group_rank", "closeunadj", "industry",
    ),
    # What a split rescales: adjusted prices and volumes, and the ratios of highs, lows or volume.
    "screener_split_prices_daily": (
        "open", "high", "low", "close", "volume", "sma10d", "sma20d", "sma50d", "sma150d", "sma200d",
        "sma200_lag_30d", "ema21d", "ema50d", "high_5d", "high_30d", "high_90d", "high_52w", "low_5d",
        "low_30d", "low_90d", "low_52w", "avg_vol_5d", "avg_vol_20d", "avg_vol_30d", "avg_vol_50d",
        "avg_vol_60d", "avg_vol_90d", "true_range", "atr_5", "atr_14", "atr_21", "atr_14_pct",
        "stage_slope30_atr", "price_vs_52w_high", "price_within_25pct_52w_high", "vcp_proximity_90d",
        "price_vs_52w_low", "price_30pct_above_52w_low", "price_70pct_above_52w_low", "breakout_signal",
        "vcp_consolidation_days_5pct_30d", "vcp_atr_compression_5d_90d", "vcp_tightness_5d_90d",
        "vcp_max_drawdown_90d", "vcp_volume_dryup_5d_90d", "minervini_tt_score_full",
        "minervini_tt_score_light", "minervini_tt_score_enhanced", "minervini_tt_all_conditions_full",
        "minervini_tt_all_conditions_light", "minervini_tt_all_conditions_enhanced", "adv20_dollar",
    ),
    # What a dividend also rescales.
    "daily_total_return": (
        "openadj", "highadj", "lowadj", "closeadj", "total_return_5d", "total_return_10d",
        "total_return_1m", "total_return_3m", "total_return_6m", "total_return_1y",
    ),
}
"""Component table -> the fields of ``screener_price_tech_daily`` it stores (#1682): the one copy of
the assignment. Each table's key is its declared one (:func:`stock_key`). A field keeps its public table, name,
prefix, meaning and look-back support. Only the SQL that reads it differs, so a saved document never
changes. A component may hold other columns; only the fields named here are the screener's."""

SCREENER_COMPONENTS_ACTIVE = False
"""The switch: whether queries read the component tables. Off, they read ``screener_price_tech_daily``."""

_components_active: ContextVar[bool | None] = ContextVar("screener_components_active", default=None)

STOCK_ID = "permaticker"
"""The column that identifies a stock through its renames. It joins tables and is never a field an
author can use, so no field list holds it (ADR 0071 rule 5)."""

_NOT_JOINED_KEYS = frozenset({STOCK_ID, "ticker", "date", "model_type", "created_at", "build_id"})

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
    # A 0-100 rating, admitted with ADR 0106 (#983).
    "high_growth_momentum_rating",
})
"""Numbers whose names look priced but that are ratios, percentages or ratings (basis ``none``)."""

SCREENER_FLAGS = frozenset({
    "breakout_signal", "price_above_sma20d", "price_above_sma50d", "price_above_sma150d",
    "price_above_sma200d", "sma50d_above_sma150d", "sma50d_above_sma200d", "sma150d_above_sma200d",
    "sma200d_rising_30d", "sma200d_rising_150d", "sma20d_crossover_up", "price_30pct_above_52w_low",
    "price_70pct_above_52w_low", "price_within_25pct_52w_high", "minervini_tt_all_conditions_full",
    "minervini_tt_all_conditions_light", "minervini_tt_all_conditions_enhanced",
    "insider_cluster_buy_flag", "inst_calendardate_complete",
    # As-reported growth flags, admitted with ADR 0105 (#983): 1, 0 or unknown.
    "arq_eps_acceleration_qoq", "arq_revenue_acceleration_qoq", "arq_eps_acceleration_q2",
    "arq_eps_acceleration_q3", "arq_revenue_acceleration_q2", "arq_revenue_acceleration_q3",
    "arq_pmi_up_q2", "arq_pmi_up_q3", "ary_eps_acceleration_fy", "ary_revenue_acceleration_fy",
})
"""Integer columns that are 1/0 flags by name, exposed as true/false."""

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


@contextmanager
def use_screener_components(active: bool) -> Iterator[None]:
    """Compile with the component assignment on or off, whatever the switch says (to compare the two)."""
    token = _components_active.set(active)
    try:
        yield
    finally:
        _components_active.reset(token)


def _reads_components() -> bool:
    chosen = _components_active.get()
    return SCREENER_COMPONENTS_ACTIVE if chosen is None else chosen


def screener_row_table() -> str:
    """The table whose rows a ``screener`` query reads, and every other table is joined to."""
    return SCREENER_CORE_TABLE if _reads_components() else SCREENER_TABLE


def stock_key(table: str) -> str:
    """The column that names a stock in ``table``'s declared key: ``permaticker``, or ``ticker``."""
    return STOCK_ID if STOCK_ID in shipped_transforms().get(table, {}).get("key", ()) else "ticker"


def screener_join_key(table: str) -> str:
    """The stock column ``table`` is joined on to :func:`screener_row_table`, with ``date`` (ADR 0071 rule 4).

    It is ``ticker`` while the present table's rows are read. With the component tables it is
    ``permaticker``, and a table that does not declare ``(permaticker, date)`` as its key is refused:
    joined by ticker, a renamed stock would lose the rows still under its former one.
    """
    if not _reads_components():
        return "ticker"
    for name in (screener_row_table(), table):
        key = shipped_transforms().get(name, {}).get("key", [])
        if list(key) != [STOCK_ID, "date"]:
            raise RuntimeError(f"{name} can't be joined to the divided price tables: its key is "
                               f"({', '.join(key)}) and must be ({STOCK_ID}, date)")
    return STOCK_ID


def screener_component(field: str) -> str | None:
    """The component joined to read a spine field, or ``None`` when :func:`screener_row_table` holds it."""
    if not _reads_components():
        return None
    return next((table for table, fields in SCREENER_COMPONENTS.items()
                 if field in fields and table != SCREENER_CORE_TABLE), None)


def screener_source_tables() -> frozenset[str]:
    """Every table a ``screener`` query can read, and the spine, which the stored screens also read."""
    return frozenset(screener_field_tables().values()) | (frozenset(SCREENER_COMPONENTS) if _reads_components()
                                                          else frozenset())


def _table_columns(table: str) -> tuple[tuple[str, str, str], ...]:
    rows = [
        (str(f["column"]), str(f["type"]), str(f.get("description") or ""))
        for f in _fields_doc()
        if f.get("table") == table
    ]
    return tuple(sorted(rows))


@lru_cache(maxsize=1)
def screener_columns() -> tuple[tuple[str, str, str], ...]:
    """``(column, clickhouse_type, description)`` of every spine column in the catalog.

    A field that only a component still stores keeps its place among them (#1682).
    """
    columns = {c[0]: c for c in _table_columns(SCREENER_TABLE)}
    for table, fields in SCREENER_COMPONENTS.items():
        for column in _table_columns(table):
            if column[0] in fields:
                columns.setdefault(column[0], column)
    return tuple(sorted(columns.values()))


@lru_cache(maxsize=1)
def _sibling_candidates() -> tuple[tuple[str, FieldSpec, ColumnVerdict], ...]:
    """``(table, spec, verdict)`` of each queryable sibling column: the one place admission is decided.

    A name on the spine, or on an earlier sibling, is left out (rule 3); storage columns are too.
    """
    seen = {c for c, _, _ in screener_columns()}
    out: list[tuple[str, FieldSpec, ColumnVerdict]] = []
    for table in SCREENER_SIBLING_TABLES:
        for column, ch_type, description in _table_columns(table):
            if column in seen:
                continue
            seen.add(column)
            spec = _sibling_spec(column, ch_type, description)
            if spec is not None:
                out.append((table, spec, column_verdict(table, column)))
    return tuple(out)


@lru_cache(maxsize=1)
def _admitted() -> tuple[tuple[str, FieldSpec], ...]:
    """``(table, spec)`` of every ``screener`` field: the spine's, then each sibling column that passes."""
    spine = [(SCREENER_TABLE, spec) for spec in _catalog_specs(screener_columns())]
    return (*spine, *((table, spec) for table, spec, verdict in _sibling_candidates() if verdict.passes))


@lru_cache(maxsize=1)
def screener_sibling_columns() -> tuple[tuple[str, str, str, str], ...]:
    """``(table, column, clickhouse_type, description)`` of each admitted sibling column."""
    admitted = {(table, spec.name) for table, spec in _admitted() if table != SCREENER_TABLE}
    return tuple(
        (table, column, ch_type, description)
        for table in SCREENER_SIBLING_TABLES
        for column, ch_type, description in _table_columns(table)
        if (table, column) in admitted
    )


@lru_cache(maxsize=1)
def screener_held_out() -> dict[str, ColumnVerdict]:
    """``field -> verdict`` of each sibling column the point-in-time check keeps out (rule 5).

    The stated difference listed on #482: the column, its table and the source it failed on.
    """
    return {spec.name: verdict for _, spec, verdict in _sibling_candidates() if not verdict.passes}


@lru_cache(maxsize=1)
def screener_not_joined() -> dict[str, str]:
    """``field -> table`` of each column of a table the source does not join (rule 6), and that
    no joined table supplies under the same name."""
    held = screener_held_out()
    joined = set(screener_field_tables())
    return {
        column: table
        for table in SCREENER_NOT_JOINED
        for column, _, _ in _table_columns(table)
        if column not in _NOT_JOINED_KEYS and column not in joined and column not in held
    }


@lru_cache(maxsize=1)
def screener_field_tables() -> dict[str, str]:
    """``field -> table`` for every field of the ``screener`` source (ADR 0071 rule 2).

    The lowering joins a sibling table, left on
    :func:`screener_join_key` and ``date``, only when a query reads
    one of its fields.
    """
    return {spec.name: table for table, spec in _admitted()}


@lru_cache(maxsize=1)
def screener_text_columns() -> dict[str, str]:
    """``field -> "enum" | "date"`` for the admitted sibling columns that read as text (rule 3).

    An ``Enum8`` column is text with its labels; a ``Date`` column is ISO-8601 text, as ``date`` is.
    """
    kinds = {}
    for table, column, ch_type, _ in screener_sibling_columns():
        inner = _bare(ch_type)
        if inner == "Date":
            kinds[column] = "date"
        elif inner.startswith("Enum8("):
            kinds[column] = "enum"
    return kinds


@lru_cache(maxsize=1)
def screener_text() -> dict[str, tuple[str, str | None, str]]:
    """``column -> (title, unit, definition)`` from each column's entity metadata (#605, ADR 0082 rule 2).

    Spine columns first; a sibling column's text is used only where the spine has no such name.
    """
    out: dict[str, tuple[str, str | None, str]] = {}
    for table in (SCREENER_TABLE, *SCREENER_COMPONENTS, *SCREENER_SIBLING_TABLES):
        for f in _fields_doc():
            if f.get("table") != table or str(f["column"]) in out:
                continue
            if f["column"] not in SCREENER_COMPONENTS.get(table, (f["column"],)):
                continue
            meta = f.get("metadata") or {}
            out[str(f["column"])] = (
                str(meta.get("title") or ""), meta.get("unit"), str(meta.get("definition") or ""),
            )
    return out


def _sibling_spec(column: str, ch_type: str, description: str) -> FieldSpec | None:
    """A sibling column's field: dates and enums are text, ``DateTime`` is storage (rule 3)."""
    inner = _bare(ch_type)
    if column == STOCK_ID or column in SCREENER_EXCLUDED or inner.startswith("DateTime"):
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
    if column == STOCK_ID or column in SCREENER_EXCLUDED:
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
    return FieldCatalog(spec for _, spec in _admitted())


__all__ = [
    "PRICED_NAME",
    "SCREENER_BASIS",
    "SCREENER_COMPONENTS",
    "SCREENER_COMPONENTS_ACTIVE",
    "SCREENER_CORE_TABLE",
    "SCREENER_EXCLUDED",
    "SCREENER_FLAGS",
    "SCREENER_NOT_JOINED",
    "SCREENER_SCALE_FREE",
    "SCREENER_SIBLING_TABLES",
    "SCREENER_STRINGS_AS_TEXT",
    "SCREENER_TABLE",
    "SCREENER_TABLE_PREFIXES",
    "STOCK_ID",
    "clickhouse_result_type",
    "screener_catalog",
    "screener_columns",
    "screener_component",
    "screener_field_tables",
    "screener_held_out",
    "screener_join_key",
    "screener_not_joined",
    "screener_row_table",
    "screener_sibling_columns",
    "screener_source_tables",
    "screener_text",
    "screener_text_columns",
    "stock_key",
    "use_screener_components",
]
