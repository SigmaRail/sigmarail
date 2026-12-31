"""The screener's spine divided into component tables, joined by the compiler (#1682).

Synthetic rows in ``clickhouse local``. The core table there has only its own columns, so a
statement that read a joined field from it would fail.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date
from itertools import combinations

import pytest
from sigmarail_spec.lang import parse_query, screener_catalog, screener_field_tables, unsupported_look_back_reads
from sigmarail_spec.lang.point_in_time import shipped_transforms
from sigmarail_spec.lang.screen_mask import screen_hash, screen_mask
from sigmarail_spec.lang.screener import (
    SCREENER_COMPONENTS,
    SCREENER_SIBLING_TABLES,
    SCREENER_TABLE,
    STOCK_ID,
    screener_join_key,
    screener_not_joined,
    screener_row_table,
    screener_source_tables,
    stock_key,
    use_screener_components,
)

from sigmarail.lang import SqlLoweringError
from sigmarail.lang.query_range_sql import held_rows_range_to_sql, query_range_columns_sql, query_range_to_sql
from sigmarail.lang.query_sql import held_rows_to_sql, query_tables, query_to_sql, sibling_alias

CORE, SPLIT, RETURN = "screener_core_daily", "screener_split_prices_daily", "daily_total_return"
RATINGS, STAGES = "screener_ratings_daily", "screener_stage_weekly_daily"
#: Every table a screener query can join.
JOINED = (*SCREENER_COMPONENTS, *SCREENER_SIBLING_TABLES)

#: Weekdays from 2024-01-01: close, high, closeadj and rs_rating of each stock on each session.
DAYS = [date(2024, 1, d) for d in (1, 2, 3, 4, 5, 8)]
CLOSE = {"AAA": [10, 11, 12, 11, 13, 14], "BBB": [20, 19, 18, 17, 16, 15], "CCC": [5, 5, 6, 7, 6, 8]}
RATING = {"AAA": [90, 90, 90, 90, 90, 90], "BBB": [80, 80, 80, 80, 80, 80], "CCC": [50, 50, 50, 50, 50, 95]}


#: A sibling table's fields on each session: BBB pays no dividend, and CCC has no row at all.
DIVIDEND = {"AAA": [40, 41, 42, 43, 44, 45], "BBB": [None] * 6}
STAGE = {"AAA": "2", "BBB": "4"}


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    """Every joined table has the key it must declare before the switch goes on."""
    for table in JOINED:
        monkeypatch.setitem(shipped_transforms()[table], "key", [STOCK_ID, "date"])


def _create(table: str, columns: str, engine: str) -> str:
    """A table with the key it declares. Only a table keyed by ID has one; AAA's is ID-AAA unless a row says."""
    key = stock_key(table)
    stock = f"{STOCK_ID} String DEFAULT concat('ID-', ticker), " if key == STOCK_ID else ""
    return (f"CREATE TABLE {table} ({stock}ticker String, date Date, {columns}, lastupdated DateTime"
            f"{', is_deleted UInt8 DEFAULT 0' if 'is_deleted' in engine else ''}) {engine} "
            f"PARTITION BY toYear(date) ORDER BY ({key}, date);")


def _tables(missing: tuple[tuple[str, int], ...] = (), after: str = "") -> str:
    """The component tables, today's one table and two siblings.

    ``missing`` split-price rows are left out; ``after`` runs once every table is filled.
    """
    rows = [(t, i) for t in CLOSE for i in range(len(DAYS))]
    spine = ",".join(f"('{t}','{DAYS[i]}',{2 * CLOSE[t][i]},{RATING[t][i]},'{'Energy' if t == 'BBB' else 'Tech'}',now())"
                     for t, i in rows)
    split = ",".join(f"('{t}','{DAYS[i]}',{CLOSE[t][i]},{CLOSE[t][i] + 1},{int(CLOSE[t][i] > 9)},now())"
                     for t, i in rows if (t, i) not in missing)
    dividend = ",".join(f"('{t}','{DAYS[i]}',{CLOSE[t][i] / 2},now())" for t, i in rows)
    ratings = ",".join(f"('{t}','{DAYS[i]}',{'NULL' if v is None else v},now())"
                       for t, values in DIVIDEND.items() for i, v in enumerate(values))
    stages = ",".join(f"('{t}','{d}','{stage}',now())" for t, stage in STAGE.items() for d in DAYS)
    engine = "ENGINE = ReplacingMergeTree(lastupdated, is_deleted)"
    present = "ENGINE = ReplacingMergeTree(lastupdated)"
    number = "Nullable(Float64)"
    return f"""
{_create(CORE, f"closeunadj {number}, rs_rating {number}, sector String", engine)}
{_create(SPLIT, f"close {number}, high {number}, minervini_tt_score_full UInt8 DEFAULT 0", engine)}
{_create(RETURN, f"closeadj {number}", engine)}
{_create(RATINGS, f"dividend_rating {number}", present)}
{_create(STAGES, "stage_primary String", present)}
INSERT INTO {CORE} (ticker, date, closeunadj, rs_rating, sector, lastupdated) VALUES {spine};
INSERT INTO {SPLIT} (ticker, date, close, high, minervini_tt_score_full, lastupdated) VALUES {split};
INSERT INTO {RETURN} (ticker, date, closeadj, lastupdated) VALUES {dividend};
INSERT INTO {RATINGS} (ticker, date, dividend_rating, lastupdated) VALUES {ratings};
INSERT INTO {STAGES} (ticker, date, stage_primary, lastupdated) VALUES {stages};
CREATE TABLE {SCREENER_TABLE} {present} PARTITION BY toYear(date) ORDER BY (ticker, date) AS
  SELECT s.ticker AS ticker, s.date AS date, s.closeunadj AS closeunadj, s.rs_rating AS rs_rating, s.sector AS sector,
    s.lastupdated AS lastupdated, p.close AS close, p.high AS high,
    p.minervini_tt_score_full AS minervini_tt_score_full, d.closeadj AS closeadj FROM {CORE} s
  JOIN {SPLIT} p ON p.ticker = s.ticker AND p.date = s.date JOIN {RETURN} d ON d.ticker = s.ticker AND d.date = s.date;
{after}
"""


def _run(statement: tuple[str, dict], *, missing: tuple = (), after: str = "") -> list[list[str]]:
    sql, values = statement
    args = ["clickhouse", "local", "--multiquery"]
    for name, value in values.items():
        if isinstance(value, list):
            value = "[" + ",".join(f"'{v}'" for v in value) + "]"
        args.append(f"--param_{name}={value}")
    out = subprocess.run([*args, "--query", f"{_tables(missing, after)} {sql} FORMAT TSV;"], capture_output=True,
                         text=True, timeout=120, stdin=subprocess.DEVNULL, check=False)
    assert out.returncode == 0, out.stderr[-2000:] + sql
    return [line.split("\t") for line in out.stdout.strip().splitlines() if line]


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def gt(left: dict, right: dict) -> dict:
    return {"type": "gt", "left": left, "right": right}


def every(*items: dict) -> dict:
    return {"type": "all", "items": list(items)}


def lag(field: str, sessions: int) -> dict:
    return {"type": "lag", "of": ref(field), "sessions": lit(sessions)}


def _query(**parts) -> dict:
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}, **parts}


TOP_RATED = gt(ref("rs_rating"), lit(70))
BY_CLOSE = [{"expr": ref("close"), "direction": "desc"}]
#: A close that crosses above the dividend-adjusted close of two sessions before, for well-rated stocks: all three tables.
CROSS = every(gt(ref("close"), {"type": "mul", "left": lit(2.2), "right": lag("closeadj", 2)}), TOP_RATED)

QUERIES = {
    "one_component": _query(fields={"ticker": ref("ticker"), "px": ref("close"), "rs": ref("rs_rating")},
                            where=TOP_RATED, order_by=BY_CLOSE, limit=lit(2)),
    "component_filter": _query(where=every(gt(ref("close"), lit(9)), TOP_RATED), order_by=BY_CLOSE),
    "rank_and_as_raw": _query(
        fields={"ticker": ref("ticker"), "raw": {"type": "as_raw", "of": ref("closeadj")},
                "k": {"type": "rank", "of": ref("close"), "direction": "desc", "within": ref("sector")}},
        where=TOP_RATED),
    "look_back_three_tables": _query(
        fields={"ticker": ref("ticker"), "before": lag("close", 1),
                "top": {"type": "window", "fn": "max", "of": ref("high"), "sessions": lit(3)}},
        where=CROSS, order_by=BY_CLOSE),
    "look_back_unfiltered": _query(
        fields={"ticker": ref("ticker"), "ups": {"type": "count", "when": gt(ref("close"), lag("closeunadj", 1)),
                                                 "sessions": lit(2)}},
        order_by=[{"expr": {"type": "window", "fn": "min", "of": ref("close"), "sessions": lit(4)}, "direction": "asc"}]),
}


def _statements(query, params=None) -> dict[str, tuple[str, dict]]:
    out = {}
    for day in (DAYS[3], DAYS[-1]):
        out[f"one day {day}"] = query_to_sql(query, as_of=day)
        out[f"listed {day}"] = held_rows_to_sql(query, as_of=day, tickers=["CCC", "BBB"])
    span = {"start": DAYS[2], "end": DAYS[-1]}
    out["period"] = query_range_to_sql(query, **span)
    out["period columns"] = query_range_columns_sql(query, dict(query.fields), **span)
    out["period listed"] = held_rows_range_to_sql(query, tickers=["CCC", "BBB"], **span)
    return out


# --- what a person writes doesn't change --------------------------------------------------------


def test_the_assignment_names_every_spine_field_once():
    fields = [f for names in SCREENER_COMPONENTS.values() for f in names]
    assert {t: len(names) for t, names in SCREENER_COMPONENTS.items()} == {CORE: 53, SPLIT: 52, RETURN: 10}
    spine = {f for f, table in screener_field_tables().items() if table == SCREENER_TABLE}
    assert sorted(fields) == sorted(spine - {"ticker", "date"})


def test_a_moved_field_keeps_its_name_meaning_and_hashes():
    data = QUERIES["look_back_three_tables"]
    before = (screen_hash(screen_mask(data)), parse_query(data).model_dump_json(), list(screener_catalog()))
    with use_screener_components(True):
        assert (screen_hash(screen_mask(data)), parse_query(data).model_dump_json(),
                list(screener_catalog())) == before
        assert screener_field_tables()["close"] == SCREENER_TABLE, "px.close stays px.close"
        assert unsupported_look_back_reads(parse_query(data)) == []


@pytest.mark.parametrize("name", sorted(QUERIES))
def test_no_component_is_named_with_the_switch_off(name):
    query = parse_query(QUERIES[name])
    with use_screener_components(False):
        assert query_tables(query) == {SCREENER_TABLE}
        for sql, _ in _statements(query).values():
            assert "JOIN" not in sql and not any(table in sql for table in SCREENER_COMPONENTS)


def test_the_deployed_switch_reads_the_divided_tables():
    assert screener_row_table() == CORE and query_tables(parse_query(QUERIES["one_component"])) >= {CORE}


# --- which tables are read ----------------------------------------------------------------------


def test_only_the_components_a_query_uses_are_joined():
    day = {"as_of": DAYS[-1]}
    with use_screener_components(True):
        none, _ = query_to_sql(parse_query(_query(where=TOP_RATED)), **day)
        one, _ = query_to_sql(parse_query(QUERIES["one_component"]), **day)
        both, _ = query_to_sql(parse_query(QUERIES["look_back_three_tables"]), **day)
        assert query_tables(parse_query(QUERIES["one_component"])) == {CORE, SPLIT}
        assert query_tables(parse_query(QUERIES["rank_and_as_raw"])) == {CORE, SPLIT, RETURN}
        assert {SCREENER_TABLE, CORE, SPLIT, RETURN} < screener_source_tables()
    assert "JOIN" not in none and f"FROM {CORE} AS s FINAL" in none
    assert SCREENER_TABLE not in none + one + both
    assert one.count("LEFT ANY JOIN") == 1 and RETURN not in one
    assert f"SELECT {stock_key(RETURN)}, date, closeadj FROM {RETURN} FINAL" in both and f"FROM {SPLIT} FINAL" in both


def test_filters_on_the_spine_limit_what_a_component_reads():
    with use_screener_components(True):
        one, values = query_to_sql(parse_query(QUERIES["component_filter"]), as_of=DAYS[-1])
        back, _ = query_to_sql(parse_query(QUERIES["look_back_three_tables"]), as_of=DAYS[-1])
        span, _ = query_range_to_sql(parse_query(QUERIES["component_filter"]), start=DAYS[0], end=DAYS[-1])
    passing = f"{STOCK_ID} IN (SELECT s.{STOCK_ID} FROM {CORE} AS s FINAL WHERE s.date"
    by_return_key = passing.replace(STOCK_ID, stock_key(RETURN))
    assert (f"SELECT {STOCK_ID}, date, close FROM {SPLIT} FINAL WHERE date = {{as_of: DATE}} AND "
            f"{passing} = {{as_of: DATE}} AND (s.rs_rating > {{p0: Float64}}))") in one
    assert values["p0"] == 70.0, "the filter on close can't limit the table that holds close"
    assert f"FROM {RETURN} FINAL WHERE (date >= {{history_from: DATE}} AND date <= {{as_of: DATE}}) AND {by_return_key}" in back
    assert f"FROM {SPLIT} FINAL WHERE date BETWEEN {{range_start: DATE}} AND {{range_end: DATE}} AND {passing}" in span


def test_a_sibling_beside_a_look_back_is_still_refused():
    data = _query(fields={"ticker": ref("ticker"), "stage": ref("stage_primary")}, where=CROSS)
    with use_screener_components(True), pytest.raises(SqlLoweringError, match="stage_primary"):
        query_to_sql(parse_query(data), as_of=DAYS[-1])


# --- the rows -----------------------------------------------------------------------------------


@_needs_local
def test_a_one_day_screen_reads_a_component():
    with use_screener_components(True):
        assert _run(query_to_sql(parse_query(QUERIES["one_component"]), as_of=DAYS[-1])) == [
            ["BBB", "15", "80"], ["AAA", "14", "90"]]


@_needs_local
def test_a_look_back_across_all_three_tables():
    """AAA on Jan 8: close 14 > 2.2 x closeadj of Jan 4 (5.5) = 12.1; highs 12, 14, 15. BBB: 15 < 2.2 x 8.5.

    CCC: 8 > 2.2 x 3.5 = 7.7, and its rating is 95 only on Jan 8, so its earlier sessions must be read too.
    """
    with use_screener_components(True):
        assert _run(query_to_sql(parse_query(QUERIES["look_back_three_tables"]), as_of=DAYS[-1])) == [
            ["AAA", "13", "15"], ["CCC", "6", "9"]]


@_needs_local
@pytest.mark.parametrize("name", sorted(QUERIES))
def test_every_statement_returns_the_present_tables_rows(name):
    query = parse_query(QUERIES[name])
    present = {k: sorted(_run(s)) if k == "period columns" else _run(s)
               for k, s in _statements(query).items()}
    with use_screener_components(True):
        divided = {k: sorted(_run(s)) if k == "period columns" else _run(s) for k, s in _statements(query).items()}
    assert divided == present
    assert present["period"] and present[f"one day {DAYS[-1]}"], "the fixture selects rows"


@_needs_local
def test_a_missing_component_row_reads_unknown_and_drops_no_stock():
    fields = {"ticker": ref("ticker"), "px": ref("close"), "score": ref("minervini_tt_score_full"),
              "adj": ref("closeadj"), "before": lag("close", 1)}
    gone = (("BBB", 5),)
    with use_screener_components(True):
        plain = parse_query(_query(fields={k: v for k, v in fields.items() if k != "before"}, order_by=BY_CLOSE))
        assert _run(query_to_sql(plain, as_of=DAYS[-1]), missing=gone) == [
            ["AAA", "14", "1", "7"], ["CCC", "8", "0", "4"], ["BBB", "\\N", "\\N", "7.5"]]
        back = parse_query(_query(fields=fields))
        assert _run(query_to_sql(back, as_of=DAYS[-1]), missing=gone) == [
            ["AAA", "14", "1", "7", "13"], ["BBB", "\\N", "\\N", "7.5", "16"], ["CCC", "8", "0", "4", "6"]]
        # The session still counts: one session before Jan 8 is Jan 5, whose missing price stays unknown.
        assert _run(query_to_sql(back, as_of=DAYS[-1]), missing=(("BBB", 4),))[1] == ["BBB", "15", "1", "7.5", "\\N"]
        listed = held_rows_to_sql(parse_query(QUERIES["component_filter"] | {"fields": {
            "ticker": ref("ticker"), "score": ref("minervini_tt_score_full")}}), as_of=DAYS[-1], tickers=["BBB"])
        assert _run(listed, missing=gone) == [["BBB", "\\N"]]


# --- beside the tables that were already joined -------------------------------------------------

#: One field of each table a query can read: the main table, its two components and two siblings.
FIELD = {CORE: "rs_rating", SPLIT: "close", RETURN: "closeadj", RATINGS: "dividend_rating", STAGES: "stage_primary"}
#: Those fields on Jan 8, by stock. CCC has no row in either sibling.
JAN_8 = {"AAA": ["90", "14", "7", "45", "2"], "BBB": ["80", "15", "7.5", "\\N", "4"],
         "CCC": ["95", "8", "4", "\\N", "\\N"]}
PAIRS = [p for n in (2, 3, 5) for p in combinations(FIELD, n)]


def _beside(tables: tuple[str, ...], **parts) -> dict:
    return _query(fields={"ticker": ref("ticker"), **{f"f{i}": ref(FIELD[t]) for i, t in enumerate(tables)}}, **parts)


@_needs_local
@pytest.mark.parametrize("tables", PAIRS, ids=lambda p: "+".join(FIELD[t] for t in p))
def test_fields_of_any_tables_are_read_together(tables):
    query = parse_query(_beside(tables))
    with use_screener_components(True):
        assert query_tables(query) == {CORE, *tables}
        rows = _run(query_to_sql(query, as_of=DAYS[-1]))
    place = list(FIELD)
    assert rows == [[t, *(JAN_8[t][place.index(table)] for table in tables)] for t in ("AAA", "BBB", "CCC")]


@_needs_local
@pytest.mark.parametrize("sibling", [RATINGS, STAGES])
@pytest.mark.parametrize("component", [CORE, SPLIT, RETURN])
def test_a_sibling_filters_and_orders_beside_a_component_in_every_statement(component, sibling):
    known = {"type": "is_known", "arg": ref(FIELD[sibling])}
    query = parse_query(_beside((component, sibling), where=every(known, gt(ref(FIELD[component]), lit(1))),
                                order_by=[{"expr": ref(FIELD[component]), "direction": "desc"},
                                          {"expr": ref(FIELD[sibling]), "direction": "asc"}], limit=lit(2)))
    present = {k: sorted(_run(s)) if "columns" in k else _run(s) for k, s in _statements(query).items()}
    with use_screener_components(True):
        divided = {k: sorted(_run(s)) if "columns" in k else _run(s) for k, s in _statements(query).items()}
    assert divided == present
    assert "AAA" in {row[0] for row in divided[f"one day {DAYS[-1]}"]}


@_needs_local
@pytest.mark.parametrize("component", [CORE, SPLIT, RETURN])
@pytest.mark.parametrize("beside", [CORE, SPLIT, RETURN])
def test_a_look_back_in_one_table_beside_a_field_of_another(component, beside):
    """The look-back is one session before Jan 8, which is Jan 5."""
    before = {CORE: ["90", "80", "50"], SPLIT: ["13", "16", "6"], RETURN: ["6.5", "8", "3"]}
    query = parse_query(_query(fields={"ticker": ref("ticker"), "before": lag(FIELD[component], 1),
                                       "now": ref(FIELD[beside])}))
    with use_screener_components(True):
        rows = _run(query_to_sql(query, as_of=DAYS[-1]))
    now = list(FIELD).index(beside)
    assert rows == [[t, before[component][i], JAN_8[t][now]] for i, t in enumerate(("AAA", "BBB", "CCC"))]


@pytest.mark.parametrize("sibling", [RATINGS, STAGES])
@pytest.mark.parametrize("component", [CORE, SPLIT, RETURN])
def test_a_look_back_beside_a_sibling_is_refused_in_every_table(component, sibling):
    query = parse_query(_query(fields={"ticker": ref("ticker"), "before": lag(FIELD[component], 1),
                                       "beside": ref(FIELD[sibling])}))
    for components in (False, True):
        with use_screener_components(components), pytest.raises(SqlLoweringError, match=FIELD[sibling]):
            query_to_sql(query, as_of=DAYS[-1])


# --- rows marked deleted ------------------------------------------------------------------------


def _delete(table: str, ticker: str, day: date) -> str:
    """A later version of the row that marks it deleted, in a part of its own."""
    key = stock_key(table)
    stock = f"ID-{ticker}" if key == STOCK_ID else ticker
    return (f"SYSTEM STOP MERGES {table}; INSERT INTO {table} ({key}, date, lastupdated, is_deleted) "
            f"VALUES ('{stock}', '{day}', now() + 60, 1);")


@_needs_local
def test_a_component_row_marked_deleted_reads_unknown():
    query = parse_query(_query(fields={"ticker": ref("ticker"), "px": ref("close"), "adj": ref("closeadj")}))
    with use_screener_components(True):
        for statement in (query_to_sql(query, as_of=DAYS[-1]),
                          held_rows_to_sql(query, as_of=DAYS[-1], tickers=["AAA", "BBB", "CCC"])):
            assert _run(statement, after=_delete(SPLIT, "BBB", DAYS[-1]) + _delete(RETURN, "CCC", DAYS[-1])) == [
                ["AAA", "14", "7"], ["BBB", "\\N", "7.5"], ["CCC", "8", "\\N"]]
        back = parse_query(_query(fields={"ticker": ref("ticker"), "before": lag("close", 1)}))
        assert _run(query_to_sql(back, as_of=DAYS[-1]), after=_delete(SPLIT, "BBB", DAYS[4])) == [
            ["AAA", "13"], ["BBB", "\\N"], ["CCC", "6"]]


@_needs_local
def test_a_main_table_row_marked_deleted_is_no_row():
    query = parse_query(QUERIES["component_filter"])
    gone = _delete(CORE, "BBB", DAYS[-1])
    with use_screener_components(True):
        assert _run(query_to_sql(query, as_of=DAYS[-1]), after=gone) == [["AAA"]]
        assert _run(held_rows_to_sql(query, as_of=DAYS[-1], tickers=["BBB"]), after=gone) == []
        assert _run(query_range_to_sql(query, start=DAYS[4], end=DAYS[-1]), after=gone) == [
            ["2024-01-05", "BBB", "1"], ["2024-01-05", "AAA", "2"], ["2024-01-08", "AAA", "1"]]


def test_every_read_of_a_component_is_final():
    with use_screener_components(True):
        for data in QUERIES.values():
            for sql, _ in _statements(parse_query(data)).values():
                for table in SCREENER_COMPONENTS:
                    assert sql.count(f"FROM {table} ") == (sql.count(f"FROM {table} FINAL")
                                                           + sql.count(f"FROM {table} AS s FINAL")), table


# --- the key a join uses ------------------------------------------------------------------------


def _joined_on(sql: str, table: str) -> str:
    """The stock column of the join to ``table``."""
    alias = sibling_alias(table)
    return re.search(rf"\bON {alias}\.(\w+) = s\.\1 AND {alias}\.date = s\.date", sql).group(1)


def test_every_join_of_the_divided_tables_is_by_id():
    query = parse_query(_beside((CORE, SPLIT, RETURN, RATINGS, STAGES)))
    with use_screener_components(True):
        # The list of a period's members reads no field, so it joins nothing.
        for sql in (sql for name, (sql, _) in _statements(query).items() if name != "period"):
            assert {t: _joined_on(sql, t) for t in (SPLIT, RETURN, RATINGS, STAGES)} == dict.fromkeys(
                (SPLIT, RETURN, RATINGS, STAGES), STOCK_ID)
    # The former one table is keyed by ticker, so a sibling already keyed by ID still joins to it on ticker.
    with use_screener_components(False):
        sql, _ = query_to_sql(query, as_of=DAYS[-1])
        assert stock_key(screener_row_table()) == "ticker" and STOCK_ID not in sql
        assert _joined_on(sql, STAGES) == "ticker"


@pytest.mark.parametrize("key", [["ticker", "date"], ["date", STOCK_ID], [STOCK_ID, "date", "action"]])
@pytest.mark.parametrize("table", JOINED)
def test_the_divided_tables_refuse_a_table_with_another_key(monkeypatch, table, key):
    monkeypatch.setitem(shipped_transforms()[table], "key", key)
    said = (f"^{table} can't be joined to the divided price tables: its key is \\({', '.join(key)}\\) "
            rf"and must be \({STOCK_ID}, date\)$")
    with use_screener_components(True), pytest.raises(RuntimeError, match=said):
        screener_join_key(SPLIT if table == CORE else table)
    with use_screener_components(False):
        assert screener_join_key(table) == "ticker"


@pytest.mark.parametrize("table", [CORE, SPLIT, RETURN, RATINGS, STAGES])
def test_no_statement_falls_back_to_a_join_by_ticker(monkeypatch, table):
    monkeypatch.setitem(shipped_transforms()[table], "key", ["ticker", "date"])
    query = parse_query(_beside((CORE, SPLIT, RETURN, RATINGS, STAGES)))
    span = {"start": DAYS[2], "end": DAYS[-1]}
    with use_screener_components(True):
        for compiled in (lambda: query_to_sql(query, as_of=DAYS[-1]),
                         lambda: held_rows_to_sql(query, as_of=DAYS[-1], tickers=["AAA"]),
                         lambda: query_range_columns_sql(query, dict(query.fields), **span)):
            with pytest.raises(RuntimeError, match=f"^{table} can't be joined"):
                compiled()


@pytest.mark.parametrize("table", [CORE, SPLIT, RETURN])
def test_no_look_back_falls_back_to_a_join_by_ticker(monkeypatch, table):
    monkeypatch.setitem(shipped_transforms()[table], "key", ["ticker", "date"])
    with use_screener_components(True), pytest.raises(RuntimeError, match=f"^{table} can't be joined"):
        query_to_sql(parse_query(QUERIES["look_back_three_tables"]), as_of=DAYS[-1])


def test_the_id_is_not_a_field_a_person_can_use():
    assert STOCK_ID not in {spec.name for spec in screener_catalog()}
    assert STOCK_ID not in screener_not_joined()
    with pytest.raises(SqlLoweringError), use_screener_components(True):
        query_to_sql(parse_query(_query(fields={"id": ref(STOCK_ID, "param")})), as_of=DAYS[-1])


def _renamed(table: str, old: str, new: str, days: str = "1") -> str:
    """Give the ``old`` stock's rows its new ticker on some dates, under the same ID."""
    return (f"INSERT INTO {table} SELECT * REPLACE ('{new}' AS ticker, now() + 60 AS lastupdated) "
            f"FROM (SELECT * FROM {table} FINAL WHERE ticker = '{old}' AND {days});")


@_needs_local
def test_a_renamed_stock_keeps_its_history_through_a_join():
    """AAA becomes NEW in the main table; the prices still say AAA. Its ID finds all of them."""
    query = parse_query(_query(fields={"ticker": ref("ticker"), "px": ref("close"), "before": lag("close", 1),
                                       "top": {"type": "window", "fn": "max", "of": ref("high"), "sessions": lit(6)}},
                               where=gt(ref("rs_rating"), lit(85))))
    with use_screener_components(True):
        whole = _renamed(CORE, "AAA", "NEW")
        assert _run(query_to_sql(query, as_of=DAYS[-1]), after=whole) == [["CCC", "8", "6", "9"], ["NEW", "14", "13", "15"]]
        # Only the last session carries the new name: the look-back still crosses to the earlier ones.
        last = _renamed(CORE, "AAA", "NEW", f"date = '{DAYS[-1]}'")
        assert _run(query_to_sql(query, as_of=DAYS[-1]), after=last) == [["CCC", "8", "6", "9"], ["NEW", "14", "13", "15"]]
        assert _run(held_rows_to_sql(query, as_of=DAYS[-1], tickers=["NEW"]), after=last) == [["NEW", "14", "13", "15"]]
        columns = query_range_columns_sql(query, dict(query.fields), start=DAYS[4], end=DAYS[-1])
        assert sorted(_run(columns, after=last)) == [
            ["2024-01-05", "AAA", "AAA", "13", "11", "\\N"], ["2024-01-08", "CCC", "CCC", "8", "6", "9"],
            ["2024-01-08", "NEW", "NEW", "14", "13", "15"]]


@_needs_local
def test_a_ticker_that_passed_to_another_company_reads_no_row_of_the_first():
    """ID-AAA is now NEW and ID-CCC took the name AAA, but only the main table has been updated."""
    passed = _renamed(CORE, "AAA", "NEW") + _renamed(CORE, "CCC", "AAA")
    query = parse_query(_query(fields={"ticker": ref("ticker"), "px": ref("close"), "before": lag("close", 1)}))
    with use_screener_components(True):
        assert _run(query_to_sql(query, as_of=DAYS[-1]), after=passed) == [
            ["AAA", "8", "6"], ["BBB", "15", "16"], ["NEW", "14", "13"]]


@_needs_local
def test_two_tickers_under_one_id_return_one_row():
    """ID-AAA also has price and rating rows under the ticker OLD, on the same dates."""
    twice = f"SYSTEM STOP MERGES {SPLIT};" + _renamed(SPLIT, "AAA", "OLD") + _renamed(RATINGS, "AAA", "OLD")
    query = parse_query(_beside((SPLIT, RATINGS)))
    with use_screener_components(True):
        for statement in (query_to_sql(query, as_of=DAYS[-1]),
                          held_rows_to_sql(query, as_of=DAYS[-1], tickers=["AAA", "BBB", "CCC"])):
            assert _run(statement, after=twice) == [["AAA", "14", "45"], ["BBB", "15", "\\N"], ["CCC", "8", "\\N"]]
