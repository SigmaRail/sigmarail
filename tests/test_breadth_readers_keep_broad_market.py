"""ADR 0130 rule 3: the regime readers keep reading the broad market's breadth.

With ``broad_market_breadth`` keyed (universe, date), a reader that joins it on date alone would
pick up the S&P 500's row too. Each reader runs here on ``clickhouse local`` with its own view and
its sources' real tables, on synthetic SPY sessions, once with broad-market breadth only and once
with S&P 500 rows of other values beside it: the two outputs must be the same, row for row.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from sigmarail.sql_script import split_sql_statements
from sigmarail.transform_sql import chunk_insert_sql, parse_transform

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="needs clickhouse local")

SCHEMA = Path(__file__).resolve().parents[1] / "src" / "sigmarail" / "sql" / "schema"
#: Each reader, and a column that shows which breadth it read, with its value on every session
#: when it reads the broad market's (0.70 of stocks above their 200-day average; the S&P 500
#: rows hold 0.40). 82 stores no breadth: at 0.70 its 200-day breadth is not weak.
READERS = {
    "81-schema-market_regime_signals_daily.sql": ("toString(breadth_200d_raw)", "0.7"),
    "82-schema-enhanced_bear_market_signals.sql": ("confirmation_conditions", "no_confirmation"),
    "100-schema-regime_signals_canonical.sql": ("toString(s_breadth200_raw)", "0.7"),
    "110-schema-market_context_daily.sql": ("toString(pct_above_sma200d)", "0.7"),
}


def _sessions(n: int, start: date = date(2024, 1, 1)) -> list[date]:
    days, d = [], start
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


DAYS = _sessions(30)


def _table_ddl(table: str) -> str:
    """The one CREATE TABLE for ``table`` among the schema files."""
    found = []
    for path in sorted(SCHEMA.glob("*.sql")):
        for statement in split_sql_statements(path.read_text(encoding="utf-8")):
            if re.search(rf"(?m)^CREATE TABLE IF NOT EXISTS {table}\s*$", statement):
                found.append(statement)
    assert len(found) == 1, (table, len(found))
    return found[0] + ";\n"


def _world(spec, with_sp500: bool) -> str:
    sql = "".join(_table_ddl(t) for t in spec.sources if t != spec.target)
    if "daily_price_sequence" in spec.sources:
        sql += "INSERT INTO daily_price_sequence (date, trade_day_num) VALUES " + ",".join(
            f"('{d}',{i + 1})" for i, d in enumerate(DAYS)) + ";\n"
    if "market_regime_signals_daily" in spec.sources:  # 110's session spine
        sql += "INSERT INTO market_regime_signals_daily (date) VALUES " + ",".join(f"('{d}')" for d in DAYS) + ";\n"
    if "daily_metrics" in spec.sources:
        rows = []
        for i, d in enumerate(DAYS):
            close = 400 + i
            rows.append(f"('SPY','{d}',{close},{close},{close},{close},{close},1e6,{close - 2},{close - 5},{close - 20})")
        sql += ("INSERT INTO daily_metrics (ticker,date,`close`,closeadj,high,low,`open`,volume,sma20d,sma50d,sma200d)"
                " VALUES " + ",".join(rows) + ";\n")
    # Breadth of the broad market on every session, and the S&P 500's at other values.
    columns = "universe,date,pct_above_sma20d,pct_above_sma50d,pct_above_sma200d,pct_above_sma20d_sma5," \
              "pct_above_sma50d_sma5,pct_above_sma200d_sma5,pct_new_highs,pct_new_lows,pct_near_52w_low,pct_near_52w_high"
    rows = [f"('broad_market','{d}',0.6,0.62,0.7,0.6,0.61,0.69,0.05,0.01,0.02,0.2)" for d in DAYS]
    if with_sp500:
        rows += [f"('sp500','{d}',0.2,0.3,0.4,0.25,0.3,0.4,0.0,0.09,0.3,0.01)" for d in DAYS]
    sql += f"INSERT INTO broad_market_breadth ({columns}) VALUES " + ",".join(rows) + ";\n"
    return sql


def _output(path: str, with_sp500: bool) -> list[str]:
    text = (SCHEMA / path).read_text(encoding="utf-8")
    spec = parse_transform(text)
    script = _world(spec, with_sp500) + text + "\n"
    script += chunk_insert_sql(spec, {"chunk_start_date": str(DAYS[0]), "chunk_end_date": str(DAYS[-1])}) + ";\n"
    # Load stamps (last_populated, computed_at and the like) differ between any two runs.
    stamps = re.findall(r"(?m)^\s*`(\w+)` (?:Nullable\()?DateTime", text)
    except_ = f" EXCEPT ({', '.join(stamps)})" if stamps else ""
    script += f"SELECT *{except_} FROM {spec.target} FINAL ORDER BY date FORMAT TSV;\n"
    script += f"SELECT 'read', {READERS[path][0]}, count() FROM {spec.target} FINAL GROUP BY 2 FORMAT TSV;\n"
    out = subprocess.run(["clickhouse", "local", "--multiquery"], input=script, capture_output=True, text=True,
                         timeout=300, check=False)
    assert out.returncode == 0, out.stderr[-4000:]
    return out.stdout.strip().splitlines()


@pytest.mark.parametrize("path", list(READERS))
def test_s_and_p_500_breadth_rows_leave_the_reader_unchanged(path):
    alone = _output(path, with_sp500=False)
    assert alone[-1].split("\t") == ["read", READERS[path][1], str(len(DAYS))]
    assert len(alone) == len(DAYS) + 1, "one row per SPY session"
    assert _output(path, with_sp500=True) == alone
