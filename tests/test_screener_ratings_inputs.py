"""screener_ratings reads only what a session knew (ADR 0106, #983).

Runs transforms 82 and 122 in ``clickhouse local`` over synthetic rows: DAILY's ratios count
from the session after their row, the industry label is the snapshot on or before the session,
and the market flag is computed by screener_ratings_daily.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform
from tests.support.old_key import keyed_text
from tests.support.ticker_gate import gate_sql, gate_write_sql, raw_table_ddl

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
RATINGS = "17-screener-ratings.sql"
RATINGS_DAILY = "178-schema-screener_ratings_daily.sql"
SOURCES = (
    "daily_fundamentals", "stage_analysis", "daily_metrics_derived", "technical_ratings", "daily",
    "ticker_classification_daily", "industry_group_strength", "market_regime_signals_daily",
    "accumulation_distribution_rating",
)
# Monday 2024-06-03 to Wednesday 2024-06-05; Friday 2024-05-31 before them.
SESSIONS = ("2024-06-03", "2024-06-04", "2024-06-05")

needs_local = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")


def _config(name):
    return json.loads(re.search(r"COMMENT '(\{.*\})'\nAS", (SCHEMA / name).read_text()).group(1))


def _create_table(name):
    pattern = re.compile(rf"(?m)^CREATE TABLE IF NOT EXISTS {name}\s*$")
    for path in sorted(SCHEMA.glob("*.sql")):
        for statement in split_sql_statements(path.read_text()):
            if pattern.search(statement):
                return statement
    raise AssertionError(name)


def _run(inserts, select, eps_growth="NULL", key="ticker"):
    """The rows ``select`` gives, by date. ``key`` is the daily slice's first key column (#1682)."""
    texts = [(SCHEMA / RATINGS).read_text(), keyed_text("screener_ratings_daily", key)]
    sql = ";\n".join(_create_table(n) for n in SOURCES) + ";\n"
    sql += raw_table_ddl("tickers") + gate_sql(admit_all=True)
    sql += "INSERT INTO tickers (`table`, permaticker, ticker) VALUES ('SEP', '101', 'AAA');\n" + gate_write_sql()
    sql += "\n".join(texts) + "\n"
    sql += "INSERT INTO daily_fundamentals (ticker, date, ary_eps_growth_3y_cagr) VALUES " + ",".join(
        f"('AAA','{d}',{eps_growth})" for d in SESSIONS) + ";\n"
    sql += "".join(i + ";\n" for i in inserts)
    params = {"chunk_start_date": SESSIONS[0], "chunk_end_date": SESSIONS[-1]}
    for text in texts:
        sql += chunk_insert_sql(parse_transform(text), params) + ";\n"
    sql += select + " FORMAT TSV;\n"
    done = subprocess.run(["clickhouse", "local", "--multiquery"], input=sql, capture_output=True, text=True,
                          timeout=300, check=False)
    assert done.returncode == 0, done.stderr[:2000]
    return {r[0]: tuple(r[1:]) for r in (line.split("\t") for line in done.stdout.splitlines())}


def test_ratings_declare_only_point_in_time_inputs():
    config = _config(RATINGS)
    assert config["reads"]["daily"] == ["pb", "pe", "ps"]
    for gone in ("daily_valuation", "tickers", "market_regime_signals_daily", "daily_fundamentals_restated"):
        assert gone not in config["sources"], gone
    assert "ticker_classification_daily" in config["sources"]
    assert config["lookback"] == "7d"
    assert not any(c.startswith("mrt_") for c in config["reads"]["daily_fundamentals"])
    assert {"art_roe", "art_currentratio", "art_grossmargin", "art_netmargin"} <= set(config["reads"]["daily_fundamentals"])
    assert "is_bull_market" not in (SCHEMA / RATINGS).read_text().split("CREATE TABLE IF NOT EXISTS screener_ratings")[1].split("ENGINE")[0]
    daily = _config(RATINGS_DAILY)
    assert "is_bull_market" not in daily["reads"]["screener_ratings"]
    assert daily["reads"]["market_regime_signals_daily"] == ["weekly_allocation_fraction"]


@needs_local
def test_valuation_for_a_session_is_unchanged_by_that_sessions_daily_row():
    # The row dated 06-04 carries a filing dated 06-04 (ps 3 -> 20): it counts from 06-05.
    got = _run(
        ["INSERT INTO daily (ticker, date, pe, pb, ps) VALUES "
         "('AAA','2024-05-31',18,4,3),('AAA','2024-06-03',18,4,3),('AAA','2024-06-04',18,4,20),('AAA','2024-06-05',18,4,20)"],
        "SELECT toString(date), valuation_rating FROM screener_ratings FINAL ORDER BY date",
    )
    assert got["2024-06-03"] == ("65",)       # (70 + 55 + 70) / 3
    assert got["2024-06-04"] == ("65",), "the filing dated 06-04 is not known on 06-04"
    assert got["2024-06-05"] == ("45",)       # (70 + 55 + 10) / 3


@needs_local
def test_valuation_is_unknown_without_a_daily_row_in_the_seven_days_before():
    got = _run(["INSERT INTO daily (ticker, date, pe, pb, ps) VALUES ('AAA','2024-05-27',18,4,3)"],
               "SELECT toString(date), ifNull(toString(valuation_rating), 'NULL') FROM screener_ratings FINAL ORDER BY date")
    # 05-27 is seven days before 06-03 and eight before 06-04.
    assert got == {"2024-06-03": ("65",), "2024-06-04": ("NULL",), "2024-06-05": ("NULL",)}


@needs_local
def test_is_leading_industry_follows_a_label_change_from_its_snapshot_session():
    got = _run(
        ["INSERT INTO ticker_classification_daily (ticker, date, sicindustry) VALUES "
         "('AAA','1970-01-01','Software'),('AAA','2024-06-04','Hardware')",
         "INSERT INTO industry_group_strength (date, industry, industry_group_rank) VALUES " + ",".join(
             f"('{d}','Software',90),('{d}','Hardware',10)" for d in SESSIONS)],
        "SELECT toString(date), toString(is_leading_industry) FROM screener_ratings FINAL ORDER BY date",
    )
    assert got == {"2024-06-03": ("true",), "2024-06-04": ("false",), "2024-06-05": ("false",)}


@needs_local
@pytest.mark.parametrize("key, value", [("ticker", "AAA"), ("permaticker", "101")])
def test_is_bull_market_is_computed_by_the_daily_slice(key, value):
    got = _run(
        ["INSERT INTO market_regime_signals_daily (date, weekly_allocation_fraction) VALUES "
         "('2024-06-03',0.8),('2024-06-04',0.5),('2024-06-05',0.2)"],
        f"SELECT toString(date), {key}, toString(is_bull_market) FROM screener_ratings_daily FINAL ORDER BY date",
        key=key,
    )
    assert got == {"2024-06-03": (value, "true"), "2024-06-04": (value, "true"), "2024-06-05": (value, "false")}


@needs_local
def test_a_stage_row_with_an_unknown_stage_reads_as_no_stage_row_does():
    # Monday's stage is 2A, scored 90. Tuesday has a row whose stage is unknown (ADR 0138 rule 6);
    # Wednesday has no row. The score's other two parts are known on all three days.
    got = _run(
        ["INSERT INTO stage_analysis (ticker, date, stage_code, stage_quality) VALUES "
         "('AAA','2024-06-03','2A',90),('AAA','2024-06-04',NULL,NULL)",
         "INSERT INTO daily_metrics_derived (ticker, date, breakout_signal) VALUES "
         + ",".join(f"('AAA','{d}',1)" for d in SESSIONS)],
        "SELECT toString(date), toString(weinstein_score), toString(minervini_score), "
        "toString(is_stage_2_advancing), toString(oneil_score) FROM screener_ratings FINAL ORDER BY date",
        eps_growth="0.40",
    )
    unknown = "\\N"
    assert got == {
        "2024-06-03": ("100", "80", "true", "40"),  # 90 of 90; (100 + 40 + 100) / 3
        "2024-06-04": (unknown, unknown, unknown, "40"),
        "2024-06-05": (unknown, unknown, unknown, "40"),
    }
