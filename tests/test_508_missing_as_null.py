"""A value the source doesn't have is stored as NULL, never 0 (ADR 0003, #508).

The four transforms run in order over synthetic rows, as populate runs them:
``daily_fundamentals`` -> ``screener_fundamentals_daily`` -> ``screener_ratings`` ->
``screener_ratings_daily``. Tickers:

* ``AAA`` has every input, so every rating is a number;
* ``NUL`` has a ticker row and prices but no fundamentals, valuation, stage or technical rows;
* ``ZRO`` reports a real ROE of exactly 0, which stays 0, not NULL;
* ``NEG`` reports a negative ROE, which is the bottom of the 0-100 scale, not below it;
* ``GAP`` has trailing fundamentals but no 3-year growth history.

The SQL runs in ``clickhouse local`` when the binary is installed (no server, no Docker); CI's
integration job runs the same checks on its managed ClickHouse.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform
from tests.support.ticker_gate import gate_sql, gate_write_sql

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DAY = date(2024, 6, 3)
FUND_DATE = date(2024, 3, 31)

SOURCES = (
    "tickers", "daily_metrics", "mrt", "mrt_derived", "art", "art_derived", "mrq", "mrq_derived",
    "arq", "arq_derived", "mry", "mry_derived", "ary", "ary_derived", "stage_analysis",
    "daily_metrics_derived", "market_regime_signals_daily", "technical_ratings", "daily", "ticker_classification_daily",
    "industry_group_strength", "accumulation_distribution_rating", "ary_derived_restated", "art_derived_restated",
)
TRANSFORMS = (
    "15-schema-daily_fundamentals.sql",
    "15-schema-daily_fundamentals_restated.sql",
    "177-schema-screener_fundamentals_daily.sql",
    "17-screener-ratings.sql",
    "178-schema-screener_ratings_daily.sql",
)
TICKERS = ("AAA", "NUL", "ZRO", "NEG", "GAP")


def _create_table(name: str) -> str:
    pattern = re.compile(rf"(?m)^CREATE TABLE IF NOT EXISTS {name}\s*$")
    for path in sorted(SCHEMA.glob("*.sql")):
        for statement in split_sql_statements(path.read_text()):
            if pattern.search(statement):
                return statement
    raise AssertionError(f"no CREATE TABLE for {name}")


def _world() -> str:
    sql = ";\n".join(_create_table(name) for name in SOURCES) + ";\n" + gate_sql(admit_all=True)
    for name in TRANSFORMS:
        sql += (SCHEMA / name).read_text() + "\n"
    sql += "INSERT INTO tickers (`table`,permaticker,ticker,name,sector,industry,lastupdated) VALUES " + ",".join(
        f"('SEP','{i}','{t}','{t} Inc','Tech','Software',now())" for i, t in enumerate(TICKERS, 1)) + ";\n"
    sql += "INSERT INTO daily_metrics (ticker,date) VALUES " + ",".join(f"('{t}','{DAY}')" for t in TICKERS) + ";\n"
    # Trailing fundamentals: NUL has none; ZRO's ROE is a reported zero; NEG's is negative.
    # The restated MRT rows feed daily_fundamentals_restated; the ratings read the as-reported ART
    # filing (ADR 0106 rule 1), here the same values filed on FUND_DATE.
    trailing = (("AAA", 0.15, 1.5, 0.40, 0.10), ("ZRO", 0.0, 2.0, 0.30, 0.0), ("NEG", -0.5, 0.8, 0.20, -0.3),
                ("GAP", 0.25, 1.0, 0.50, 0.20))
    sql += "INSERT INTO art (ticker,date,reportperiod,calendardate,roe,currentratio,grossmargin,netmargin) VALUES " + ",".join(
        f"('{t}','{FUND_DATE}','{FUND_DATE}','{FUND_DATE}',{roe},{cr},{gm},{nm})" for t, roe, cr, gm, nm in trailing) + ";\n"
    sql += "INSERT INTO art_derived (ticker,date,datekey,reportperiod,calendardate,filings) VALUES " + ",".join(
        f"('{t}','{FUND_DATE}','{FUND_DATE}','{FUND_DATE}','{FUND_DATE}',1)" for t, *_ in trailing) + ";\n"
    sql += ("INSERT INTO mrt (ticker,date,roe,currentratio,grossmargin,netmargin,revenue) VALUES "
            f"('AAA','{FUND_DATE}',0.15,1.5,0.40,0.10,1000),"
            f"('ZRO','{FUND_DATE}',0.0,2.0,0.30,0.0,500),"
            f"('NEG','{FUND_DATE}',-0.5,0.8,0.20,-0.3,200),"
            f"('GAP','{FUND_DATE}',0.25,1.0,0.50,0.20,300);\n")
    sql += ("INSERT INTO ary_derived (ticker,date,eps_growth_3y_cagr,revenue_growth_3y_cagr) VALUES "
            f"('AAA','{FUND_DATE}',0.30,0.20),('ZRO','{FUND_DATE}',0.0,0.0),('NEG','{FUND_DATE}',-0.1,0.05);\n")
    sql += ("INSERT INTO arq_derived (ticker,date,eps_growth_yoy,revenue_growth_yoy,fcf_growth_yoy,"
            "eps_growth_qoq,revenue_growth_qoq,eps_acceleration_qoq,revenue_acceleration_qoq) VALUES "
            f"('AAA','{FUND_DATE}',0.50,0.40,0.20,0.30,0.10,1,0);\n")
    # DAILY's ratios of the session before DAY (ADR 0106 rule 2); the row dated DAY must not count.
    sql += f"INSERT INTO daily (ticker,date,pe,pb,ps) VALUES ('AAA','2024-05-31',18,4,3),('AAA','{DAY}',1,1,1);\n"
    sql += f"INSERT INTO stage_analysis (ticker,date,stage_code,stage_quality) VALUES ('AAA','{DAY}','2A',72);\n"
    sql += ("INSERT INTO daily_metrics_derived (ticker,date,breakout_signal,vcp_consolidation_days_5pct_30d,"
            "vcp_atr_compression_5d_90d,vcp_volume_dryup_5d_90d,vcp_proximity_90d) VALUES "
            f"('AAA','{DAY}',0,6,0.3,0.5,0.95),('ZRO','{DAY}',1,NULL,NULL,NULL,NULL);\n")
    sql += f"INSERT INTO stage_analysis (ticker,date,stage_code,stage_quality) VALUES ('ZRO','{DAY}','1',45);\n"
    sql += ("INSERT INTO technical_ratings (ticker,date,technical_rating,setup_quality_rating,technical_composite) "
            f"VALUES ('AAA','{DAY}',80,60,70);\n")
    sql += ("INSERT INTO accumulation_distribution_rating (ticker,date,accumulation_distribution_rating,"
            f"volume_score,pocket_pivot_score,volume_ratio_score,obv_score) VALUES ('AAA','{DAY}',75,30,0,15,10);\n")
    sql += f"INSERT INTO market_regime_signals_daily (date,weekly_allocation_fraction) VALUES ('{DAY}',0.8);\n"
    params = {"chunk_start_date": str(DAY), "chunk_end_date": str(DAY)}
    sql += gate_write_sql()  # as a populate run does before its first transform (ADR 0135 rule 12)
    for name in TRANSFORMS:
        sql += chunk_insert_sql(parse_transform((SCHEMA / name).read_text()), params) + ";\n"
    return sql


READS = {
    "daily_fundamentals": ("ary_eps_growth_3y_cagr", "arq_eps_growth_yoy"),
    "daily_fundamentals_restated": ("mrt_roe", "mrt_currentratio", "mrt_revenue"),
    "screener_fundamentals_daily": ("mrt_roe", "mrt_currentratio", "mrt_revenue", "ary_eps_growth_3y_cagr", "arq_eps_growth_yoy"),
    "screener_ratings": (
        "growth_rating", "valuation_rating", "health_rating", "profitability_rating", "dividend_rating",
        "high_growth_momentum_rating", "fundamental_composite", "weinstein_score", "oneil_score",
        "minervini_score", "overall_score", "classification", "screen_eps_yearly", "screen_combo_yearly",
        "screens_passed", "has_vcp_setup", "is_leading_industry", "is_stage_2_advancing",
    ),
    "screener_ratings_daily": (
        "technical_rating", "technical_composite", "growth_rating", "profitability_rating",
        "classification", "accumulation_distribution_rating", "obv_score", "is_bull_market",
    ),
}

#: ``got[table][ticker][column]``; NULL is None, numbers are floats, other values strings.
Got = dict[str, dict[str, dict[str, object]]]


def _read_sql(table: str) -> str:
    cols = ", ".join(f"ifNull(toString({c}), 'NULL')" for c in READS[table])
    return f"SELECT '{table}', ticker, {cols} FROM {table} FINAL ORDER BY ticker"


def _value(text: object) -> object:
    if text in ("NULL", None):
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return text


def _parse(rows) -> Got:
    got: Got = {}
    for table, ticker, *values in rows:
        got.setdefault(table, {})[ticker] = {c: _value(v) for c, v in zip(READS[table], values)}
    return got


def _run_local(script: str) -> Got:
    reads = "".join(_read_sql(t) + " FORMAT TSV;\n" for t in READS)
    out = subprocess.run(
        ["clickhouse", "local", "--multiquery"], input=script + reads,
        capture_output=True, text=True, timeout=300, check=False,
    )
    assert out.returncode == 0, out.stderr[-4000:]
    return _parse([line.split("\t") for line in out.stdout.strip().splitlines()])


def _run_server(script: str) -> Got:
    import clickhouse_connect

    host = os.environ["SIGMARAIL_TEST_CLICKHOUSE_HOST"]
    port = int(os.environ["SIGMARAIL_TEST_CLICKHOUSE_HTTP_PORT"])
    database = "t508_missing_as_null"
    admin = clickhouse_connect.get_client(host=host, port=port, username="default", password="")
    admin.command(f"DROP DATABASE IF EXISTS {database}")
    admin.command(f"CREATE DATABASE {database}")
    try:
        client = clickhouse_connect.get_client(host=host, port=port, username="default", password="",
                                               database=database)
        for statement in split_sql_statements(script):
            client.command(statement)
        rows = [row for table in READS for row in client.query(_read_sql(table)).result_rows]
        client.close()
        return _parse(rows)
    finally:
        admin.command(f"DROP DATABASE IF EXISTS {database}")
        admin.close()


# --- the checks, shared by the local and server runs --------------------------------------------

def check_missing_fundamentals_are_null(run):
    got = run(_world())
    for table in ("daily_fundamentals", "daily_fundamentals_restated", "screener_fundamentals_daily"):
        rows = got[table]
        assert set(rows) == set(TICKERS), table
        assert rows["NUL"] == {c: None for c in READS[table]}, table
    for table in ("daily_fundamentals_restated", "screener_fundamentals_daily"):
        assert got[table]["AAA"]["mrt_roe"] == pytest.approx(0.15)
        assert got[table]["ZRO"]["mrt_roe"] == 0.0, f"{table}: a reported zero stays 0"
    for table in ("daily_fundamentals", "screener_fundamentals_daily"):
        assert got[table]["GAP"]["ary_eps_growth_3y_cagr"] is None, table
        assert got[table]["AAA"]["arq_eps_growth_yoy"] == pytest.approx(0.50), table


def check_missing_ratings_are_null(run):
    rows = run(_world())["screener_ratings"]
    nul = rows["NUL"]
    for column in READS["screener_ratings"]:
        if column == "screens_passed":
            assert nul[column] == 0.0
        else:
            assert nul[column] is None, f"NUL {column} = {nul[column]!r}"

    aaa = rows["AAA"]
    assert aaa["growth_rating"] == pytest.approx(25.0)          # (30 + 20) / 2
    assert aaa["health_rating"] == pytest.approx(30.0)          # 1.5 * 20
    assert aaa["profitability_rating"] == pytest.approx(30.0)   # 0.15 * 200
    assert aaa["valuation_rating"] == pytest.approx(65.0)       # (70 + 55 + 70) / 3
    assert aaa["dividend_rating"] is None, "not computed: unavailable, not 0"
    assert aaa["fundamental_composite"] == pytest.approx((25 + 65 + 30 + 30 + 0) / 5)
    assert aaa["weinstein_score"] == pytest.approx(80.0)        # 72 * 100 / 90
    assert aaa["oneil_score"] == pytest.approx(30.0)
    assert aaa["minervini_score"] == pytest.approx((80 + 30 + 50) / 3)
    assert aaa["overall_score"] == pytest.approx(70 * 0.6 + 30 * 0.4)
    assert aaa["classification"] == "WATCHLIST"
    assert aaa["high_growth_momentum_rating"] is not None
    assert aaa["screen_eps_yearly"] == "true" and aaa["screen_combo_yearly"] == "false"
    assert aaa["is_stage_2_advancing"] == "true" and aaa["has_vcp_setup"] == "true"

    assert rows["ZRO"]["profitability_rating"] == 0.0, "a reported zero ROE rates 0"
    assert rows["ZRO"]["growth_rating"] == 0.0
    # A breakout decides the VCP part without the consolidation count: (50 + 0 + 100) / 3.
    assert rows["ZRO"]["minervini_score"] == pytest.approx((50 + 0 + 100) / 3)
    assert rows["NEG"]["profitability_rating"] == 0.0, "negative ROE clamps to the scale's bottom"
    gap = rows["GAP"]
    assert gap["profitability_rating"] == pytest.approx(50.0)
    assert gap["growth_rating"] is None and gap["oneil_score"] is None
    assert gap["screen_eps_yearly"] is None and gap["fundamental_composite"] is None


def check_missing_joined_rows_are_null_in_the_daily_slice(run):
    rows = run(_world())["screener_ratings_daily"]
    nul = rows["NUL"]
    assert nul.pop("is_bull_market") == "true", "the market regime row exists for the date"
    assert nul == {c: None for c in READS["screener_ratings_daily"] if c != "is_bull_market"}
    aaa = rows["AAA"]
    assert aaa["technical_rating"] == pytest.approx(80.0)
    assert aaa["accumulation_distribution_rating"] == 75.0
    assert rows["ZRO"]["technical_rating"] is None, "no technical_ratings row"
    assert rows["ZRO"]["profitability_rating"] == 0.0


CHECKS = (
    check_missing_fundamentals_are_null,
    check_missing_ratings_are_null,
    check_missing_joined_rows_are_null_in_the_daily_slice,
)


def test_fundamental_value_columns_are_nullable():
    for name, table in (("15-schema-daily_fundamentals.sql", "daily_fundamentals"),
                        ("15-schema-daily_fundamentals_restated.sql", "daily_fundamentals_restated"),
                        ("177-schema-screener_fundamentals_daily.sql", "screener_fundamentals_daily")):
        ddl = _create_table(table)
        assert not re.search(r"`\w+` (Float64|Float32|Int8) COMMENT", ddl), name


_needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


@_needs_local
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_missing_as_null_in_clickhouse_local(check):
    check(_run_local)


@pytest.mark.integration
@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_missing_as_null_on_the_test_clickhouse(check, global_client):
    check(_run_server)
