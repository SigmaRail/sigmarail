"""Every transform view declares its lineage, and reads only what it declares (ADR 0068 rule 4).

Each ``xform_*`` view's COMMENT declares ``sources``, ``grain``, ``lookback``,
``lookahead_sessions``, ``benchmarks`` and ``reads``. The populate derives a
piece's inputs from them (docs/architecture/populate-lineage.md §3), so a read
the COMMENT leaves out would leave a piece current when its input changed.

The ClickHouse checks are two:

* each view's sources are built with only the declared columns plus each
  table's sorting key, and ``EXPLAIN`` on the view must resolve;
* the view runs (``LIMIT 0``) against the full, empty schema, and every column
  ``system.query_log`` records for it must be declared. This catches a read that
  the first check cannot: a column missing from a subquery resolves to an outer
  alias of the same name (most views end with ``now() AS lastupdated``).

A scoped view also reads its chunk's tickers from ``lineage_work`` through
``lineage_chunk`` (ADR 0127 rule 4). That is the populate's work set, not a data
input, so both checks give it to every view and no COMMENT declares it.

Static tests check that windows (``ROWS n PRECEDING``, ``lagInFrame``,
``- INTERVAL n DAY``) fit inside the declared ``lookback`` and that quoted
tickers match ``benchmarks``.
"""

from __future__ import annotations

import copy
import math
import re
import uuid
from typing import Callable, Dict, List, Optional, Tuple

import pytest

from sigmarail.refresh_scope import LINEAGE_KEYS, Lookback, transform_lineage
from sigmarail.transform_sql import (
    TransformSpec,
    _param_literal,
    _strip_sql_comments,
    discover_transform_specs,
    parse_transform,
)
from tests.support.lineage_work import create_lineage_work

MODULES = ["analyst_estimates"]

#: The populate's work set, which a scoped view reads its tickers from; not lineage.
WORK_TABLES = {"lineage_work", "lineage_chunk"}

#: The table behind a plain view that a transform declares as a source: the log names both.
SOURCE_VIEW_TABLES = {"checked_actions": "checked_action_steps"}
#: The ticker gate (ADR 0135): its rows come from declared sources, so its own reads are not a table's.
GATE_VIEWS = {"admitted_tickers"}


def gate_view_ddl() -> str:
    """The gate over the narrowed sources a reader declares.

    The definition's query under the stored table's name: no run writes the stored table
    here, and a reader's rows still come from the definition's sources (rule 12).
    """
    from sigmarail import ticker_gate

    (definition,) = [
        statement for statement in ticker_gate.gate_statements(ticker_gate.GATE_SCHEMA_FILE.read_text())
        if re.match(r"CREATE\s+VIEW", statement, re.I)
    ]
    assert definition.count(f" {ticker_gate.GATE_DEFINITION} AS ") == 1
    return definition.replace(f" {ticker_gate.GATE_DEFINITION} AS ", f" {ticker_gate.GATE_VIEW} AS ")

#: A value for each view parameter, so EXPLAIN can expand the view.
PARAM_SAMPLES = {
    "chunk_start_date": "2024-01-01",
    "chunk_end_date": "2024-01-31",
    "work_build": "test-build",
    "work_target": "test",
    "work_round": 1,
    "work_chunk": 1,
    "work_parts": 1,
    "work_part": 0,
}

#: Without these, ClickHouse resolves a column missing from a subquery's own
#: tables against the outer query, which would hide an undeclared read.
NO_CORRELATION = ("allow_correlated_subqueries", "allow_experimental_correlated_subqueries")


def _specs() -> List[TransformSpec]:
    return discover_transform_specs(modules=MODULES)


def _by_view(name: str) -> TransformSpec:
    return next(s for s in _specs() if s.view_name == name)


# --- declarations (no database) --------------------------------------------------


def test_every_transform_view_declares_its_lineage():
    problems = []
    for spec in _specs():
        try:
            spec.lineage
        except ValueError as e:
            problems.append(f"{spec.view_name}: {e}")
    assert not problems, "\n".join(problems)


def test_every_view_param_has_a_sample():
    missing = {p for spec in _specs() for p in spec.param_names} - set(PARAM_SAMPLES)
    assert not missing, f"add an EXPLAIN sample for view parameters {sorted(missing)}"


def _config(**changes):
    config = copy.deepcopy(_by_view("xform_relative_strength").config)
    for key, value in changes.items():
        if value is None:
            config.pop(key)
        else:
            config[key] = value
    return config


@pytest.mark.parametrize("key", LINEAGE_KEYS)
def test_a_view_without_a_lineage_key_fails(key):
    with pytest.raises(ValueError, match="missing lineage keys: " + key):
        transform_lineage(_config(**{key: None}))


@pytest.mark.parametrize(
    "changes, message",
    [
        ({"grain": "weekly"}, "grain must be one of"),
        ({"grain": None}, "missing lineage keys: grain"),
        ({"lookback": "12m"}, "lookback must be"),
        ({"lookback": -1}, "lookback must be"),
        ({"lookahead_sessions": "5d"}, "lookahead_sessions must be"),
        ({"benchmarks": "SPY"}, "benchmarks must list"),
        ({"reads": ["relative_strength_ranks"]}, "reads must map"),
        ({"reads": {"relative_strength_ranks": [], "relative_strength_base": [], "sep": []}}, "not sources: sep"),
        ({"reads": {"relative_strength_ranks": []}}, "reads omits sources: relative_strength_base"),
        ({"reads": {"relative_strength_ranks": ["rs_rating", "rs_rating"], "relative_strength_base": []}}, "twice"),
        (
            {"reads": {"relative_strength_ranks": {"columns": ["rs_rating"], "by": "date"}, "relative_strength_base": []}},
            "grain is 'date'",
        ),
        (
            {"reads": {"relative_strength_ranks": {"columns": ["rs_rating"], "by": "ticker"}, "relative_strength_base": []}},
            "can only be 'date'",
        ),
        ({"sources": ["relative_strength_ranks", "relative_strength_ranks"]}, "twice"),
        ({"sources": ["relative_strength_ranks", "relative_strength_base", "relative_strength"]}, "own target"),
    ],
)
def test_malformed_lineage_fails(changes, message):
    with pytest.raises(ValueError, match=message):
        transform_lineage(_config(**changes))


def test_by_is_optional():
    config = _config()
    config["reads"]["relative_strength_ranks"] = {"columns": ["rs_rating"]}
    assert not transform_lineage(config).reads["relative_strength_ranks"].by_date


def test_lineage_values():
    lineage = _by_view("xform_screener_forward_returns_daily").lineage
    assert lineage.grain == "ticker"
    assert lineage.lookback == Lookback("sessions", 0)
    assert lineage.lookahead_sessions == 21
    assert lineage.reads["screener_price_tech_daily"].by_date
    # It computes its universe averages from every ticker's prices; it reads nothing back.
    assert lineage.self_read is None

    assert _by_view("xform_sata_score").lineage.lookback == Lookback("days", 45)
    assert _by_view("xform_daily_metrics").lineage.lookback == Lookback("sessions", 350)
    assert _by_view("xform_screener_price_tech_daily").lineage.lookback.unbounded
    assert _by_view("xform_mrq").lineage.lookahead_sessions is None
    # An as-reported table holds one row per filing; no later row changes it (ADR 0105 rule 1).
    assert _by_view("xform_arq").lineage.lookahead_sessions == 0
    assert _by_view("xform_relative_strength_base").lineage.benchmarks == ("SPY",)


def test_by_date_reads_are_the_cross_sectional_ones():
    """0032 rule 4: per-ticker transforms that compute a cross-sectional column."""
    by_date = {
        (spec.view_name, source)
        for spec in _specs()
        for source, read in spec.lineage.reads.items()
        if read.by_date
    }
    assert by_date == {
        # relative_strength_vs_sector ranks every ticker in its sector, whichever the chunk writes
        ("xform_stage_analysis", "daily_metrics"),
        ("xform_stage_analysis", "relative_strength"),
        ("xform_stage_analysis", "ticker_classification_daily"),
        ("xform_screener_forward_returns_daily", "screener_price_tech_daily"),  # ew_universe_ret_*
    }


# --- windows and benchmarks (static) ---------------------------------------------

_ROWS = re.compile(r"ROWS\s+BETWEEN\s+(\d+|UNBOUNDED|\w+\s*-\s*1)\s+PRECEDING", re.I)
_LAG = re.compile(r"lagInFrame\s*\(\s*[^,()]+(?:\([^()]*\))?\s*(?:,\s*(\d+))?", re.I)
_BACK = re.compile(
    r"-\s*INTERVAL\s+(\d+)\s+DAY|-\s*toIntervalDay\(\s*(\d+)\s*\)|addDays\([^,]+,\s*-\s*(\d+)\s*\)", re.I
)

#: Calendar days one window row spans, for views whose rows are not sessions.
DAYS_PER_ROW = {
    **dict.fromkeys(["xform_arq_derived", "xform_mrq_derived", "xform_mrt_derived", "xform_art_derived"], 92),
    **dict.fromkeys(["xform_ary_derived", "xform_mry_derived"], 366),
}
SESSION_DAYS = 7 / 5  # calendar days a session spans at least

#: Windows the scan cannot size, with the reason the declared lookback covers them.
REVIEWED_WINDOWS = {
    "xform_regime_signals_canonical": "z-score windows are named constants of at most "
    "max_lookback_trade_days = 520 sessions; it reads 800 days back",
    "xform_screener_forward_returns_daily": "the UNBOUNDED frame serves leadInFrame only (forward, "
    "declared in lookahead_sessions)",
    "xform_ema_daily": "the UNBOUNDED fold starts from the stored row before the chunk "
    "(self_reach 1, ADR 0124) or, without one, recomputes the whole ticker",
    "xform_ema_weekly": "the UNBOUNDED fold starts from the stored row before the chunk "
    "(self_reach 1, ADR 0124) or, without one, recomputes the whole ticker",
}


def _window_days(spec: TransformSpec) -> Tuple[float, bool, bool]:
    """(calendar days the view's windows reach back, has an UNBOUNDED frame, has an unsized frame)."""
    body = _strip_sql_comments(spec.body)
    frames = [m.group(1) for m in _ROWS.finditer(body)]
    rows = [int(f) for f in frames if f.isdigit()]
    rows += [int(m.group(1) or 1) for m in _LAG.finditer(body)]
    back = [int(next(g for g in m.groups() if g)) for m in _BACK.finditer(body)]
    per_row = DAYS_PER_ROW.get(spec.view_name, SESSION_DAYS)
    reach = max([r * per_row for r in rows] + back + [0])
    unbounded = any(f.upper() == "UNBOUNDED" for f in frames)
    unsized = any(not f.isdigit() and f.upper() != "UNBOUNDED" for f in frames)
    return reach, unbounded, unsized


def _lookback_days(lookback: Lookback) -> float:
    if lookback.unbounded:
        return math.inf
    return lookback.count * (SESSION_DAYS if lookback.unit == "sessions" else 1)


def test_declared_lookback_covers_every_window():
    short = []
    for spec in _specs():
        reach, unbounded, unsized = _window_days(spec)
        lookback = spec.lineage.lookback
        if spec.view_name in REVIEWED_WINDOWS:
            continue
        if unbounded and not lookback.unbounded:
            short.append(f"{spec.view_name}: UNBOUNDED PRECEDING window, lookback {lookback}")
        elif unsized:
            short.append(f"{spec.view_name}: a window the scan cannot size; review it and list it in REVIEWED_WINDOWS")
        elif _lookback_days(lookback) + 1e-9 < reach:
            short.append(f"{spec.view_name}: windows reach {reach:.0f} days back, lookback {lookback}")
    assert not short, "\n".join(short)


def test_a_lookback_shorter_than_a_window_fails():
    reach, _, _ = _window_days(_by_view("xform_relative_strength"))  # sma200d_rs_rating: 199 PRECEDING
    assert _lookback_days(Lookback("sessions", 199)) >= reach
    assert _lookback_days(Lookback("sessions", 0)) < reach
    assert _lookback_days(Lookback("days", 200)) < reach


#: Quoted tickers that are not reads of that ticker's rows, or declared
#: benchmarks read without a quoted ticker, with the reason.
REVIEWED_TICKERS = {
    "xform_daily_metrics_derived": ({"AAPL", "MSFT", "GOOGL", "AMZN", "TSLA"}, set(),
                                    "a constant risk score for the row's own ticker"),
    "xform_market_context_daily": (set(), {"SPY"},
                                   "stores SPY levels read from market_regime_signals_daily"),
}

_TICKER_LITERALS = re.compile(r"\b\w*ticker\s*(?:=|!=|IN)\s*(\(|multiIf\s*\(|')", re.I)
_QUOTED_TICKER = re.compile(r"'(\^?[A-Z][A-Z0-9.]{0,5})'")


def _quoted_tickers(body: str) -> set:
    """Quoted tickers compared with a ``*ticker`` column (``=``, ``IN (...)``, ``= multiIf(...)``)."""
    found = set()
    for m in _TICKER_LITERALS.finditer(body):
        start = m.end(1) - 1
        if body[start] == "'":
            end = body.index("'", start + 1) + 1
        else:
            depth, end = 0, start
            while end < len(body):
                depth += {"(": 1, ")": -1}.get(body[end], 0)
                end += 1
                if depth == 0:
                    break
        if re.match(r"\(\s*SELECT\b", body[start:end], re.I):
            continue  # a subquery, not a list of tickers
        found |= set(_QUOTED_TICKER.findall(body[start:end]))
    return found


def test_benchmarks_match_the_quoted_tickers():
    wrong = []
    for spec in _specs():
        quoted = _quoted_tickers(_strip_sql_comments(spec.body))
        declared = set(spec.lineage.benchmarks)
        not_reads, unquoted, _ = REVIEWED_TICKERS.get(spec.view_name, (set(), set(), ""))
        if quoted - not_reads != declared - unquoted:
            wrong.append(f"{spec.view_name}: quoted {sorted(quoted - not_reads)}, benchmarks {sorted(declared)}")
    assert not wrong, "\n".join(wrong)


def test_a_new_quoted_ticker_needs_a_benchmark():
    assert _quoted_tickers("WHERE ticker = 'QQQ' AND x.etf_ticker IN ('XLK', 'XLF')") == {"QQQ", "XLK", "XLF"}
    assert _quoted_tickers("multiIf(t.sector = 'Technology', 'XLK', '') = sfr.etf_ticker") == set()
    assert _quoted_tickers("sfr.etf_ticker = multiIf(t.sector = 'Technology', 'XLK', '')") == {"XLK"}
    assert _quoted_tickers("p.ticker IN (SELECT ticker FROM tickers WHERE `table` IN ('SFP'))") == set()


# --- reads check (ClickHouse) ------------------------------------------------------

Columns = List[Tuple[str, str, bool]]  # (name, type, in sorting key)


def _table_info(client, database: str) -> Dict[str, Tuple[str, Columns]]:
    engines = dict(client.query(
        "SELECT name, engine FROM system.tables WHERE database = {db:String}",
        parameters={"db": database},
    ).result_rows)
    info: Dict[str, Tuple[str, Columns]] = {}
    for table, name, ctype, key in client.query(
        "SELECT table, name, type, is_in_sorting_key FROM system.columns "
        "WHERE database = {db:String} ORDER BY table, position",
        parameters={"db": database},
    ).result_rows:
        info.setdefault(table, (engines.get(table, ""), []))[1].append((name, ctype, bool(key)))
    return info


def _narrowed_table_ddl(table: str, engine: str, columns: Columns, keep) -> str:
    cols = [(n, t) for n, t, key in columns if key or n in keep]
    keys = [n for n, _, key in columns if key]
    family = "ReplacingMergeTree" if engine.startswith("Replacing") else "MergeTree"
    order = "(" + ", ".join(f"`{k}`" for k in keys) + ")" if keys else "tuple()"
    body = ", ".join(f"`{n}` {t}" for n, t in cols)
    return (
        f"CREATE TABLE `{table}` ({body}) ENGINE = {family} ORDER BY {order} "
        "SETTINGS allow_nullable_key = 1"
    )


def check_declared_reads(
    admin,
    narrowed,
    narrowed_db: str,
    schema: Dict[str, Tuple[str, Columns]],
    spec: TransformSpec,
    settings: Dict[str, int],
    drop: Optional[Tuple[str, str]] = None,
) -> Optional[str]:
    """Build ``spec``'s declared reads in ``narrowed_db`` and EXPLAIN it.

    Returns None when the view resolves, else the ClickHouse error. ``drop``
    leaves one (table, column) out of the declared reads.
    """
    admin.command(f"DROP DATABASE IF EXISTS `{narrowed_db}` SYNC")
    admin.command(f"CREATE DATABASE `{narrowed_db}`")
    create_lineage_work(narrowed)
    lineage = spec.lineage
    for table, read in lineage.reads.items():
        if table not in schema:
            return f"declared source {table} is not a table in the schema"
        keep = set(read.columns) - ({drop[1]} if drop and drop[0] == table else set())
        engine, columns = schema[table]
        undeclared = keep - {n for n, _, _ in columns}
        if undeclared:
            return f"reads.{table} names columns the table lacks: {sorted(undeclared)}"
        narrowed.command(_narrowed_table_ddl(table, engine, columns, keep))
    args = ", ".join(
        f"{p}={_param_literal(PARAM_SAMPLES[p], spec.param_types.get(p))}" for p in spec.param_names
    )
    try:
        if "admitted_tickers" in (spec.body or "") and "admitted_tickers" not in spec.sources:
            narrowed.command(gate_view_ddl())
        # A view without parameters is analysed when it is created.
        narrowed.command(spec.create_ddl)
        narrowed.query(
            f"EXPLAIN SELECT * FROM {spec.view_name}" + (f"({args})" if args else ""),
            settings=settings,
        )
    except Exception as e:  # clickhouse_connect raises DatabaseError subclasses
        return str(e)
    return None


def logged_reads(client, database: str, specs: List[TransformSpec]) -> Dict[str, Dict[str, set]]:
    """Run each view (LIMIT 0) in ``database`` and return the columns ``query_log`` records per table.

    Names resolve as they do in production, against the full schema, so an
    outer alias cannot stand in for a missing column. Tuple subcolumns map to
    their column; ``system`` tables (``one``) and the view itself are left out.
    """
    tags = {}
    for spec in specs:
        args = ", ".join(
            f"{p}={_param_literal(PARAM_SAMPLES[p], spec.param_types.get(p))}" for p in spec.param_names
        )
        tag = f"lineage-{uuid.uuid4()}"
        tags[tag] = spec
        client.query(
            f"SELECT * FROM {spec.view_name}" + (f"({args})" if args else "") + " LIMIT 0",
            settings={"log_comment": tag},
        )
    client.command("SYSTEM FLUSH LOGS")
    result: Dict[str, Dict[str, set]] = {spec.view_name: {} for spec in specs}
    for tag, columns in client.query(
        "SELECT log_comment, columns FROM system.query_log "
        "WHERE log_comment IN {tags:Array(String)} AND type = 'QueryFinish'",
        parameters={"tags": list(tags)},
    ).result_rows:
        spec = tags[tag]
        for full in columns:
            db, table, column = full.split(".", 2)
            if db != database or table == spec.view_name:
                continue
            column = column.strip("`").split(".")[0].strip("`")
            result[spec.view_name].setdefault(table, set()).add(column)
    missing = [s.view_name for s in specs if not result[s.view_name] and s.sources]
    assert not missing, f"query_log recorded no reads for {missing}"
    return result


def undeclared_logged_reads(spec: TransformSpec, logged: Dict[str, set], schema) -> List[str]:
    reads = spec.lineage.reads
    out = []
    for table, columns in sorted(logged.items()):
        if table in WORK_TABLES or table in GATE_VIEWS or SOURCE_VIEW_TABLES.get(table) in reads:
            continue
        if table not in reads:
            out.append(f"{table} (table)")
            continue
        keys = {n for n, _, key in schema[table][1] if key}
        out += [f"{table}.{c}" for c in sorted(columns - keys - set(reads[table].columns))]
    return out


@pytest.fixture(scope="module")
def lineage_check(global_client):
    """The schema in a scratch database, and a callable that checks one view."""
    from sigmarail.config import get_schema_files
    from sigmarail.database import get_client
    from sigmarail.sql_script import split_sql_statements

    base = global_client.query("SELECT currentDatabase()").result_rows[0][0]
    schema_db, narrowed_db = f"{base}_lineage_schema", f"{base}_lineage_reads"
    global_client.command(f"DROP DATABASE IF EXISTS `{schema_db}` SYNC")
    global_client.command(f"CREATE DATABASE `{schema_db}`")
    global_client.command(f"CREATE DATABASE IF NOT EXISTS `{narrowed_db}`")  # get_client needs it to exist
    schema_client = get_client(database=schema_db)
    narrowed = get_client(database=narrowed_db)
    try:
        for path in get_schema_files(MODULES):
            for statement in split_sql_statements(path.read_text(encoding="utf-8")):
                if statement.strip():
                    schema_client.command(statement)
        schema = _table_info(global_client, schema_db)
        known = {name for (name,) in global_client.query(
            "SELECT name FROM system.settings WHERE name IN {names:Array(String)}",
            parameters={"names": list(NO_CORRELATION)},
        ).result_rows}
        settings = {name: 0 for name in NO_CORRELATION if name in known}

        def check(spec: TransformSpec, drop: Optional[Tuple[str, str]] = None) -> Optional[str]:
            return check_declared_reads(global_client, narrowed, narrowed_db, schema, spec, settings, drop)

        check.logged_reads = lambda specs: logged_reads(schema_client, schema_db, specs)
        check.schema = schema
        check.schema_client = schema_client
        yield check
    finally:
        schema_client.close()
        narrowed.close()
        global_client.command(f"DROP DATABASE IF EXISTS `{narrowed_db}` SYNC")
        global_client.command(f"DROP DATABASE IF EXISTS `{schema_db}` SYNC")


def test_every_view_reads_only_its_declared_columns(lineage_check: Callable):
    failures = []
    for spec in _specs():
        error = lineage_check(spec)
        if error:
            failures.append(f"{spec.view_name}: {error.splitlines()[0][:400]}")
    assert not failures, "views read columns or tables their COMMENT does not declare:\n" + "\n".join(failures)


def test_an_undeclared_column_read_fails(lineage_check: Callable):
    spec = _by_view("xform_relative_strength")
    assert "rs_rating" in spec.lineage.reads["relative_strength_ranks"].columns
    error = lineage_check(spec, drop=("relative_strength_ranks", "rs_rating"))
    assert error and "rs_rating" in error


def test_an_undeclared_table_read_fails(lineage_check: Callable):
    """A view whose COMMENT leaves out a table it reads does not resolve."""
    spec = copy.deepcopy(_by_view("xform_relative_strength"))
    del spec.config["reads"]["relative_strength_base"]
    spec.config["sources"].remove("relative_strength_base")
    error = lineage_check(spec)
    assert error and "relative_strength_base" in error


def test_the_work_table_is_not_a_declared_read(lineage_check: Callable):
    """A scoped view resolves and logs clean without declaring lineage_work (ADR 0127 rule 4)."""
    spec = _by_view("xform_ema_daily")
    assert "work_chunk" in spec.param_names
    assert not WORK_TABLES & set(spec.lineage.reads)
    assert lineage_check(spec) is None
    logged = lineage_check.logged_reads([spec])[spec.view_name]
    assert WORK_TABLES & set(logged), "the view reads its tickers from the work table"
    assert undeclared_logged_reads(spec, logged, lineage_check.schema) == []


def test_every_logged_read_is_declared(lineage_check: Callable):
    specs = _specs()
    logged = lineage_check.logged_reads(specs)
    failures = []
    for spec in specs:
        undeclared = undeclared_logged_reads(spec, logged[spec.view_name], lineage_check.schema)
        if undeclared:
            failures.append(f"{spec.view_name}: {', '.join(undeclared)}")
    assert not failures, "views read columns their COMMENT does not declare:\n" + "\n".join(failures)


#: A view whose CTE reads daily_metrics.lastupdated while its output is ``now() AS lastupdated``.
ALIAS_PROBE_SQL = """CREATE OR REPLACE VIEW xform_alias_probe (ticker, date, sata_score, lastupdated)
COMMENT '{"order":999,"target":"sata_score","sources":["daily_metrics"],"chunk_size":"1m","grain":"date","lookback":0,"lookahead_sessions":0,"benchmarks":[],"reads":{"daily_metrics":["close"]}}'
AS
WITH
source_freshness AS (
    SELECT ticker, max(lastupdated) AS source_last_updated
    FROM daily_metrics FINAL
    WHERE date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
    GROUP BY ticker
)
SELECT d.ticker, d.date, toUInt8(d.`close` > 0) AS sata_score, now() AS lastupdated
FROM daily_metrics AS d FINAL
INNER JOIN source_freshness AS f ON d.ticker = f.ticker
WHERE d.date BETWEEN {chunk_start_date:String} AND {chunk_end_date:String}
  AND f.source_last_updated > toDateTime(0)
"""


def test_a_read_hidden_by_an_outer_alias_is_caught(lineage_check: Callable):
    """The CTE reads daily_metrics.lastupdated, undeclared; the output is ``now() AS lastupdated``."""
    spec = parse_transform(ALIAS_PROBE_SQL)
    lineage_check.schema_client.command(spec.create_ddl)
    # The narrowed EXPLAIN resolves the missing column to the outer alias...
    assert lineage_check(spec) is None
    # ...and the logged reads catch it.
    logged = lineage_check.logged_reads([spec])[spec.view_name]
    assert "daily_metrics.lastupdated" in undeclared_logged_reads(spec, logged, lineage_check.schema)
