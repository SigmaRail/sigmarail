"""The range statements equal the per-date statements on every date (ADRs 0051 rule 4 and 0158).

Synthetic screener rows in ``clickhouse local``: ties, unknown values, a ticker missing on
some dates and a sector filter. For each query, the range statement's rows and positions on
each date must equal what ``query_to_sql`` returns for that ``as_of``, and the range field rows
must equal what ``held_rows_to_sql`` returns.
"""

from __future__ import annotations

import shutil
import subprocess
from datetime import date, timedelta

import pytest
from sigmarail_spec.lang import parse_query, screener_field_tables, unsupported_look_back_reads

from sigmarail.lang import SqlLoweringError
from sigmarail.lang.query_range_sql import has_history, held_rows_range_to_sql, query_range_to_sql
from sigmarail.lang.query_sql import held_rows_to_sql, query_to_sql
from sigmarail_spec.lang.screener import use_screener_components


@pytest.fixture(autouse=True)
def _one_screener_table():
    """These tables hold the former single screener table; test_screener_components.py covers the divided ones."""
    with use_screener_components(False):
        yield

DATES = [date(2024, 1, 1) + timedelta(days=i) for i in range(14) if (date(2024, 1, 1) + timedelta(days=i)).weekday() < 5]

SCREENER = """
CREATE TABLE screener_price_tech_daily (
  ticker String, date Date, closeunadj Nullable(Float64), adv20_dollar Nullable(Float64),
  rs_rating Nullable(Float64), sector String, security_type LowCardinality(String), lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
INSERT INTO screener_price_tech_daily
SELECT t, d,
  if(t = 'NUL' AND i % 3 = 0, NULL, 5 + (cityHash64(t, i) % 400) / 10),
  if(t = 'NUL', NULL, if(t IN ('TIE1', 'TIE2'), 1e6, (cityHash64(t, i, 'adv') % 50) * 1e5)),
  if(t = 'NUL' AND i % 2 = 0, NULL, (cityHash64(t, i, 'rs') % 99) + 1),
  if(t IN ('AAA', 'BBB', 'TIE1', 'GAP'), 'Technology', 'Energy'),
  if(t = 'ETF1', 'etf', 'common_stock'),
  now()
FROM (SELECT arrayJoin(['AAA','BBB','CCC','DDD','TIE1','TIE2','NUL','ETF1','GAP']) AS t) AS tt
CROSS JOIN (SELECT toDate('2024-01-01') + number AS d, toUInt32(number) AS i FROM numbers(14)
            WHERE toDayOfWeek(toDate('2024-01-01') + number) <= 5) AS dd
WHERE NOT (t = 'GAP' AND i % 4 = 1);
CREATE TABLE screener_stage_weekly_daily (
  ticker String, date Date, stage_primary Nullable(Enum8('1' = 1, '2' = 2, '3' = 3, '4' = 4)),
  price_vs_sma30w Float32, risk_level Enum8('Low' = 0, 'Medium' = 1, 'High' = 2), lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
INSERT INTO screener_stage_weekly_daily
SELECT ticker, date, if(ticker = 'CCC', NULL, 1 + cityHash64(ticker, date, 'st') % 3),
  (cityHash64(ticker, date, 'w') % 200) / 1000 - 0.1, cityHash64(ticker, date, 'r') % 3, now()
FROM screener_price_tech_daily
WHERE ticker NOT IN ('NUL', 'TIE2') AND NOT (ticker = 'AAA' AND toDayOfMonth(date) % 3 = 0);
CREATE TABLE screener_ownership_daily (
  ticker String, date Date, inst_shrholders UInt32, inst_public_asof_date Nullable(Date),
  inst_sponsor_trend Enum8('stable' = 0, 'rising' = 1, 'falling' = 2), lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
INSERT INTO screener_ownership_daily
SELECT ticker, date, 100 + cityHash64(ticker, 'h') % 50, toDate('2023-11-14'), cityHash64(ticker, 'tr') % 3, now()
FROM screener_price_tech_daily WHERE ticker NOT IN ('GAP', 'BBB');
CREATE TABLE screener_ratings_daily (
  ticker String, date Date, technical_rating Nullable(Float64), high_growth_momentum_rating Nullable(Float64),
  lastupdated DateTime
) ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
INSERT INTO screener_ratings_daily
SELECT ticker, date, if(ticker = 'DDD' AND toDayOfMonth(date) % 2 = 0, NULL, cityHash64(ticker, date, 'tr') % 99 + 1),
  cityHash64(ticker, date, 'hg') % 99 + 1, now()
FROM screener_price_tech_daily WHERE ticker != 'ETF1';
"""
"""Sibling rows (ADR 0071): ``NUL`` and ``TIE2`` have no stage row on any date and ``AAA`` misses
some; ``CCC``'s stage is NULL in storage; ``GAP`` and ``BBB`` have no ownership row."""


def ref(field: str, ns: str = "row") -> dict:
    return {"type": "ref", "ns": ns, "field": field}


def lit(value) -> dict:
    return {"type": "lit", "value": value}


def _query(**parts) -> dict:
    return {"type": "query", "version": 3, "from": "screener", "fields": {"ticker": ref("ticker")}, **parts}


QUERIES = {
    "filter_order_limit": (_query(
        where={"type": "gte", "left": ref("rs_rating"), "right": lit(30)},
        order_by=[{"expr": ref("rs_rating"), "direction": "desc"}], limit=lit(3)), {}),
    "rank_order_key_with_param_limit": (_query(
        where={"type": "eq", "left": ref("security_type"), "right": lit("common_stock")},
        order_by=[{"expr": {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc"}, "direction": "desc"}],
        limit=ref("n", "param")), {"n": 4}),
    "ties_break_on_ticker": (_query(
        order_by=[{"expr": ref("adv20_dollar"), "direction": "desc"}], limit=lit(5)), {}),
    "unknown_keys_sort_last_ascending": (_query(
        order_by=[{"expr": ref("closeunadj"), "direction": "asc"}]), {}),
    "no_order_no_limit_param_filter": (_query(
        where={"type": "gt", "left": ref("closeunadj"), "right": ref("min_px", "param")}), {"min_px": 20}),
    "rank_within_sector": (_query(
        where={"type": "gte", "left": ref("closeunadj"), "right": lit(10)},
        order_by=[{"expr": {"type": "rank", "of": ref("rs_rating"), "direction": "desc", "within": ref("sector")},
                   "direction": "desc"}, {"expr": ref("ticker"), "direction": "desc"}],
        limit=lit(2)), {}),
    "sibling_filter_and_sort_key": (_query(
        where={"type": "eq", "left": ref("stage_primary"), "right": lit("2")},
        order_by=[{"expr": ref("price_vs_sma30w"), "direction": "desc"}], limit=lit(3)), {}),
    "unknown_sibling_keys_sort_last": (_query(
        order_by=[{"expr": ref("price_vs_sma30w"), "direction": "asc"}]), {}),
    "two_siblings_rank_and_text": (_query(
        where={"type": "neq", "left": ref("inst_sponsor_trend"), "right": lit("falling")},
        order_by=[{"expr": {"type": "rank", "of": ref("inst_shrholders"), "direction": "desc", "within": ref("risk_level")},
                   "direction": "desc"}], limit=ref("n", "param")), {"n": 4}),
}


def _ch(query: str, values: dict) -> list[list[str]]:
    args = ["clickhouse", "local", "--multiquery"]
    for name, value in values.items():
        if isinstance(value, list):
            value = "[" + ",".join("'" + str(v).replace("'", "\\'") + "'" for v in value) + "]"
        args.append(f"--param_{name}={value}")
    out = subprocess.run(args + ["--query", SCREENER + query + " FORMAT TSV;"], capture_output=True, text=True,
                         timeout=120, stdin=subprocess.DEVNULL, check=True).stdout
    return [line.split("\t") for line in out.strip().splitlines() if line]


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("name", sorted(QUERIES))
def test_the_range_statement_equals_the_per_date_statement_on_every_date(name):
    data, params = QUERIES[name]
    query = parse_query(data)
    sql, values = query_range_to_sql(query, start=DATES[0], end=DATES[-1], params=params)
    by_date: dict[str, list[tuple[str, int]]] = {}
    for day, ticker, position in _ch(sql, values):
        by_date.setdefault(day, []).append((ticker, int(position)))
    for day in DATES:
        per_sql, per_values = query_to_sql(query, as_of=day, params=params)
        expected = [row[0] for row in _ch(per_sql, per_values)]
        got = by_date.get(day.isoformat(), [])
        assert [t for t, _ in got] == expected, f"{name} on {day}"
        assert [p for _, p in got] == list(range(1, len(expected) + 1)), f"{name} positions on {day}"
    assert any(by_date.values()), "the fixture selects rows"


@_needs_local
def test_a_ticker_without_a_sibling_row_reads_every_field_of_that_table_as_unknown():
    """ADR 0071 rule 4: a missing row is NULL, never 0 or empty, and the platform keeps the ticker."""
    query = parse_query(_query(fields={
        "ticker": ref("ticker"), "stage": ref("stage_primary"), "w30": ref("price_vs_sma30w"),
        "w30_known": {"type": "is_known", "arg": ref("price_vs_sma30w")}, "holders": ref("inst_shrholders"),
        "asof": ref("inst_public_asof_date"), "trend": ref("inst_sponsor_trend"),
    }))
    sql, values = query_to_sql(query, as_of=DATES[0])
    rows = {r[0]: r[1:] for r in _ch(sql, values)}
    assert rows["NUL"][:3] == ["\\N", "\\N", "0"], "no stage row: every stage field is unknown"
    assert rows["CCC"][0] == "\\N" and rows["CCC"][2] == "1", "a stored NULL stays NULL beside a known field"
    assert rows["BBB"][3:] == ["\\N", "\\N", "\\N"], "no ownership row: unknown, not 0, 1970-01-01 or 'stable'"
    assert rows["DDD"][0] in {"1", "2", "3"} and rows["DDD"][4] == "2023-11-14", "Enum8 and Date read as text"
    assert rows["DDD"][5] in {"stable", "rising", "falling"}
    assert {"NUL", "BBB", "GAP"} <= set(rows), "a missing sibling row drops no ticker"


@_needs_local
def test_a_held_ticker_without_a_sibling_row_reads_unknown():
    """ADR 0071 rule 4 in held rows (ADR 0041): the join's NULLs hold inside the outer statement."""
    query = parse_query(_query(
        fields={"ticker": ref("ticker"), "holders": ref("inst_shrholders"), "trend": ref("inst_sponsor_trend"),
                "w30": ref("price_vs_sma30w")},
        where={"type": "eq", "left": ref("inst_sponsor_trend"), "right": lit("rising")}))
    sql, values = held_rows_to_sql(query, as_of=DATES[0], tickers=["BBB", "NUL", "DDD"])
    rows = {r[0]: r[1:] for r in _ch(sql, values)}
    assert rows["BBB"][:2] == ["\\N", "\\N"], "held, no ownership row: unknown, not 0 or 'stable'"
    assert rows["NUL"][2] == "\\N", "held, no stage row: unknown"
    assert rows["DDD"][0] != "\\N" and rows["DDD"][1] in {"stable", "rising", "falling"}
    assert sql.count("SETTINGS join_use_nulls = 1") == 2, "on the joining SELECT and on the outer one"


def test_a_query_reading_no_sibling_field_joins_nothing():
    """Existing masks keep their statement, so their sql_hash and stored rows stay (ADR 0071 rule 1)."""
    for data, params in [QUERIES[n] for n in QUERIES if not n.startswith(("sibling", "unknown_sibling", "two_"))]:
        query = parse_query(data)
        for sql, _ in (query_to_sql(query, as_of=DATES[0], params=params),
                       query_range_to_sql(query, start=DATES[0], end=DATES[-1], params=params)):
            assert "JOIN" not in sql and "SETTINGS" not in sql


def test_a_query_joins_only_the_sibling_tables_it_reads():
    data, params = QUERIES["sibling_filter_and_sort_key"]
    sql, _ = query_to_sql(parse_query(data), as_of=DATES[0], params=params)
    assert sql.count("LEFT ANY JOIN") == 1 and "screener_stage_weekly_daily FINAL" in sql
    assert "screener_ownership_daily" not in sql and sql.endswith("SETTINGS join_use_nulls = 1")
    data, params = QUERIES["two_siblings_rank_and_text"]
    sql, _ = query_range_to_sql(parse_query(data), start=DATES[0], end=DATES[-1], params=params)
    assert sql.count("LEFT ANY JOIN") == 2 and sql.endswith("SETTINGS join_use_nulls = 1")


@_needs_local
def test_a_partly_admitted_sibling_table_joins_for_its_admitted_columns_only(monkeypatch):
    """ADR 0071 rule 5 (amended): a table joins for the columns the catalog admits, one by one."""
    from sigmarail.lang import query_sql

    admitted = {**query_sql.screener_field_tables(), "technical_rating": "screener_ratings_daily"}
    monkeypatch.setattr(query_sql, "screener_field_tables", lambda: admitted)
    query = parse_query(_query(
        where={"type": "gte", "left": ref("technical_rating"), "right": lit(40)},
        order_by=[{"expr": ref("price_vs_sma30w"), "direction": "desc"}], limit=lit(4)))
    sql, values = query_range_to_sql(query, start=DATES[0], end=DATES[-1])
    assert "SELECT ticker, date, technical_rating FROM screener_ratings_daily FINAL" in sql
    assert "high_growth_momentum_rating" not in sql and sql.count("LEFT ANY JOIN") == 2
    by_date: dict[str, list[str]] = {}
    for day, ticker, _ in _ch(sql, values):
        by_date.setdefault(day, []).append(ticker)
    for day in DATES:
        per_sql, per_values = query_to_sql(query, as_of=day)
        assert by_date.get(day.isoformat(), []) == [r[0] for r in _ch(per_sql, per_values)], day
    assert any(by_date.values())


def test_a_sibling_alias_is_named_after_its_table_not_its_place():
    """Admitting another table or column leaves the statement of a mask that doesn't read it alone."""
    data, params = QUERIES["sibling_filter_and_sort_key"]
    sql, _ = query_to_sql(parse_query(data), as_of=DATES[0], params=params)
    assert "AS j_stage_weekly_daily ON j_stage_weekly_daily.ticker = s.ticker" in sql


def test_a_history_query_reading_a_sibling_field_is_refused_for_now():
    query = parse_query(_query(where={"type": "gt", "left": ref("price_vs_sma30w"),
                                      "right": {"type": "lag", "of": ref("closeunadj"), "sessions": lit(5)}}))
    with pytest.raises(SqlLoweringError, match="sibling-table fields"):
        query_to_sql(query, as_of=DATES[0])


def test_the_compiler_refuses_the_fields_check_refuses_beside_a_look_back():
    """ADR 0080 rule 5: over every catalog field, one Spec function decides both."""
    tables = screener_field_tables()
    looks_back = {"type": "gt", "left": ref("marketcap"),
                  "right": {"type": "lag", "of": ref("marketcap"), "sessions": lit(5)}}
    lowered = set()
    for name in tables:
        query = parse_query(_query(fields={"ticker": ref("ticker"), "picked": ref(name)}, where=looks_back,
                                   order_by=[{"expr": ref("ticker"), "direction": "asc"}]))
        try:
            query_to_sql(query, as_of=DATES[0])
        except SqlLoweringError:
            assert unsupported_look_back_reads(query) == [("fields.picked", name)]
        else:
            assert unsupported_look_back_reads(query) == []
            lowered.add(name)
    assert lowered == {name for name, table in tables.items() if table == "screener_price_tech_daily"}


def test_queries_with_history_nodes_are_lowered_from_the_start_of_their_warm_up():
    """ADR 0114 rule 3; tests/test_condition_counts.py compares them with the per-date statement."""
    query = parse_query(_query(where={"type": "gt", "left": ref("closeunadj"),
                                      "right": {"type": "lag", "of": ref("closeunadj"), "sessions": lit(5)}}))
    assert has_history(query) and not has_history(parse_query(QUERIES["filter_order_limit"][0]))
    _, values = query_range_to_sql(query, start=DATES[0], end=DATES[-1])
    # lag 5 needs 6 sessions: history_from reads (6 * 3 + 1) // 2 + 30 = 39 days before the start.
    assert values["history_from"] == "2023-11-23" and values["range_start"] == "2024-01-01"


def test_the_range_statement_binds_every_value():
    data, params = QUERIES["rank_order_key_with_param_limit"]
    sql, values = query_range_to_sql(parse_query(data), start=DATES[0], end=DATES[-1], params=params)
    assert "2024" not in sql and "common_stock" not in sql
    assert values["range_start"] == "2024-01-01" and values["row_limit"] == 4
    assert "PARTITION BY s.date" in sql, "rank is partitioned by date"


# --- the field rows of listed tickers over a range (ADR 0158) -----------------------------------

#: DDD is left out and has rows; ZZZ is asked for and has none.
LISTED = ["AAA", "BBB", "CCC", "ETF1", "GAP", "NUL", "TIE1", "TIE2", "ZZZ"]
FIELD_ROWS = {
    "px": ref("closeunadj"),
    "adv_pct": {"type": "rank", "of": ref("adv20_dollar"), "direction": "desc"},
    "rs_low": {"type": "rank", "of": ref("rs_rating"), "direction": "asc", "within": ref("sector")},
}
SIBLING_FIELD_ROWS = {
    "stage": ref("stage_primary"), "trend": ref("inst_sponsor_trend"),
    "w30_pct": {"type": "rank", "of": ref("price_vs_sma30w"), "direction": "desc", "within": ref("risk_level")},
}


@_needs_local
@pytest.mark.parametrize("name", sorted(QUERIES))
def test_listed_tickers_rows_over_a_range_equal_the_per_date_rows_on_every_date(name):
    data, params = QUERIES[name]
    siblings = SIBLING_FIELD_ROWS if "sibling" in name else {}
    query = parse_query({**data, "fields": {"ticker": ref("ticker"), **FIELD_ROWS, **siblings}})
    sql, values = held_rows_range_to_sql(query, start=DATES[0], end=DATES[-1], tickers=LISTED, params=params)
    got = _ch(sql, values)
    expected, members = [], 0
    for day in DATES:
        rows = _ch(*held_rows_to_sql(query, as_of=day, tickers=LISTED, params=params))
        expected += [[day.isoformat(), row[0], *row] for row in rows]
        # A listed member's row is the one the Universe query itself returns.
        mine = {row[1]: row[2:] for row in got if row[0] == day.isoformat()}
        for row in _ch(*query_to_sql(query, as_of=day, params=params)):
            if row[0] in LISTED:
                assert mine[row[0]] == row, f"{name}: {row[0]} on {day}"
                members += 1
    assert got == expected
    assert members > 0 and len(got) == 78  # 8 tickers on 10 sessions, GAP without 2 of them


@_needs_local
def test_listed_tickers_ranks_over_a_range_hand_worked():
    """Two sessions, fields of A, C, D, E, X; the population is close >= 10, best rs_rating first.

    3 Feb: A 90, B 50, C 50 pass; D (rs 70) and X (rs 95) fail; E passes with rs unknown. Among
    A, B, C the tied B and C are 1st and 2nd of 3 from the bottom, so C is 1.5/3. D added alone is 3rd
    of 4 from the bottom, 3/4; X added alone is the top, 1. 4 Feb: only A and D pass, so A (rs 10) is
    1/2 and D (rs 20) is 1; C fails with rs 10 and ties A for the bottom two of 3, 1.5/3. X has no row.
    """
    rows = [("A", "2025-02-03", 10, 90), ("B", "2025-02-03", 11, 50), ("C", "2025-02-03", 12, 50),
            ("D", "2025-02-03", 9, 70), ("E", "2025-02-03", 13, "NULL"), ("X", "2025-02-03", 1, 95),
            ("A", "2025-02-04", 10, 10), ("C", "2025-02-04", 9, 10), ("D", "2025-02-04", 10, 20)]
    insert = "INSERT INTO screener_price_tech_daily VALUES " + ", ".join(
        f"('{t}', '{d}', {px}, 1, {rs}, 'S', 'common_stock', now())" for t, d, px, rs in rows) + "; "
    query = parse_query(_query(
        fields={"ticker": ref("ticker"), "pct": {"type": "rank", "of": ref("rs_rating"), "direction": "desc"}},
        where={"type": "gte", "left": ref("closeunadj"), "right": lit(10)}, limit=lit(1)))
    sql, values = held_rows_range_to_sql(
        query, start=date(2025, 2, 1), end=date(2025, 2, 28), tickers=["A", "C", "D", "E", "X"])
    assert _ch(insert + sql, values) == [
        ["2025-02-03", "A", "A", "1"], ["2025-02-03", "C", "C", "0.5"], ["2025-02-03", "D", "D", "0.75"],
        ["2025-02-03", "E", "E", "\\N"], ["2025-02-03", "X", "X", "1"],
        ["2025-02-04", "A", "A", "0.5"], ["2025-02-04", "C", "C", "0.5"], ["2025-02-04", "D", "D", "1"]]


def test_the_field_row_statement_needs_a_ticker_and_dates_in_order():
    query = parse_query(_query())
    with pytest.raises(SqlLoweringError, match="at least one ticker"):
        held_rows_range_to_sql(query, start=DATES[0], end=DATES[-1], tickers=[])
    with pytest.raises(SqlLoweringError):
        held_rows_range_to_sql(query, start=DATES[-1], end=DATES[0], tickers=["AAA"])
