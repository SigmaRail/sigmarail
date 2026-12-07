"""Every transform view declares its lineage, and reads only what it declares (ADR 0068 rule 4).

Each ``xform_*`` view's COMMENT declares ``sources``, ``grain``, ``lookback``,
``lookahead_sessions``, ``benchmarks`` and ``reads``. The populate derives a
piece's inputs from them (docs/architecture/populate-lineage.md §3), so a read
the COMMENT leaves out would leave a piece current when its input changed.

The ClickHouse check builds each view's sources with only the declared columns
plus each table's sorting key, then runs ``EXPLAIN`` on the view. A read of an
undeclared column or table fails to resolve.
"""

from __future__ import annotations

import copy
from typing import Callable, Dict, List, Optional, Tuple

import pytest

from sigmarail.refresh_scope import LINEAGE_KEYS, Lookback, transform_lineage
from sigmarail.transform_sql import TransformSpec, _param_literal, discover_transform_specs

MODULES = ["analyst_estimates"]

#: A value for each view parameter, so EXPLAIN can expand the view.
PARAM_SAMPLES = {
    "chunk_start_date": "2024-01-01",
    "chunk_end_date": "2024-01-31",
    "scope_all": 1,
    "scope_tickers": ["AAPL"],
    "force_refresh": 0,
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
            "by must be 'date'",
        ),
    ],
)
def test_malformed_lineage_fails(changes, message):
    with pytest.raises(ValueError, match=message):
        transform_lineage(_config(**changes))


def test_lineage_values():
    lineage = _by_view("xform_screener_forward_returns_daily").lineage
    assert lineage.grain == "ticker"
    assert lineage.lookback == Lookback("sessions", 0)
    assert lineage.lookahead_sessions == 21
    assert lineage.reads["screener_price_tech_daily"].by_date
    # It reads its stored universe averages back in a scoped run.
    assert lineage.self_read.columns == ("ew_universe_ret_5d", "ew_universe_ret_21d")

    assert _by_view("xform_sata_score").lineage.lookback == Lookback("days", 45)
    assert _by_view("xform_daily_metrics").lineage.lookback.unbounded
    assert _by_view("xform_arq").lineage.lookahead_sessions is None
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
        ("xform_stage_analysis", "daily_metrics"),  # relative_strength_vs_sector
        ("xform_screener_forward_returns_daily", "screener_price_tech_daily"),  # ew_universe_ret_*
    }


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
        # A view without parameters is analysed when it is created.
        narrowed.command(spec.create_ddl)
        narrowed.query(
            f"EXPLAIN SELECT * FROM {spec.view_name}" + (f"({args})" if args else ""),
            settings=settings,
        )
    except Exception as e:  # clickhouse_connect raises DatabaseError subclasses
        return str(e)
    return None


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
    global_client.command(f"CREATE DATABASE IF NOT EXISTS `{narrowed_db}`")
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
    """The view's freshness check reads its own target; without that read declared, it fails."""
    spec = copy.deepcopy(_by_view("xform_relative_strength"))
    del spec.config["reads"]["relative_strength"]
    error = lineage_check(spec)
    assert error and "relative_strength" in error
