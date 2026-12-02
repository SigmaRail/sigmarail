"""Pin the basis of the stored high/low windows (#222, ADR 0043).

Every window is a max of SEP/SFP ``high`` or a min of ``low`` over the
ticker's last N price rows in ``daily_metrics`` (a ROWS frame: a gap stretches
it, and a short history gives a partial window, not NULL): split-adjusted, not dividend
adjusted (that is ``highadj``/``lowadj``). The screener copies them from
``daily_metrics`` unchanged. Production's view definitions were read on
2026-12-02 and match (#222).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "src" / "sigmarail" / "sql" / "schema"
DAILY_METRICS = SCHEMA / "02-schema-daily_metrics.sql"
SCREENER = SCHEMA / "176-schema-screener_price_tech_daily.sql"

# window -> rows in the frame
WINDOWS = {"5d": 5, "30d": 30, "90d": 90, "52w": 252}
COLUMNS = [f"{kind}_{w}" for kind in ("high", "low") for w in WINDOWS]


def _column_comment(sql: str, column: str) -> str:
    match = re.search(rf"`{column}` Nullable\(Float64\) COMMENT '([^']*)'", sql)
    assert match, column
    return match.group(1)


@pytest.mark.parametrize("column", COLUMNS)
def test_daily_metrics_computes_each_window_from_split_adjusted_high_or_low(column):
    kind, window = column.split("_")
    sql = DAILY_METRICS.read_text()
    aggregate = "max" if kind == "high" else "min"
    pattern = (
        rf"{aggregate}\({kind}\) OVER \(PARTITION BY ticker ORDER BY date "
        rf"ROWS BETWEEN {WINDOWS[window] - 1} PRECEDING AND CURRENT ROW\) AS {column}\b"
    )
    assert re.search(pattern, sql), f"{column} must be {aggregate}({kind}) over {WINDOWS[window]} rows"
    # The high/low it reads are SEP/SFP's own split-adjusted columns; the
    # dividend-adjusted ones are separate (highadj, lowadj).
    assert re.search(rf"\b{kind} \* adj_factor AS {kind}adj\b", sql)
    comment = _column_comment(sql, column)
    assert "split-adjusted" in comment and "not dividend-adjusted" in comment
    assert f"the last {WINDOWS[window]} price rows of the ticker" in comment
    assert "trading days" not in comment


@pytest.mark.parametrize("column", COLUMNS)
def test_the_screener_copies_each_window_from_daily_metrics(column):
    sql = SCREENER.read_text()
    assert re.search(rf"\bdm\.{column}\b", sql), f"screener_price_tech_daily selects dm.{column}"
    comment = _column_comment(sql, column)
    assert "split-adjusted" in comment and "closeadj" not in comment
    assert f"(daily_metrics.{column})" in comment
    # The frame is ROWS, so a gap stretches it and a short history gives a
    # partial window: never described as N trading days.
    assert f"the last {WINDOWS[column.split('_')[1]]} price rows of the ticker" in comment
    assert "trading days" not in comment


@pytest.mark.parametrize("column", COLUMNS)
def test_entity_docs_and_spec_say_split_adjusted(column):
    from sigmarail_spec.lang.screener import SCREENER_BASIS

    assert SCREENER_BASIS[column] == "split_adjusted"
    for path, table in (
        (SCHEMA / "02-schema-daily_metrics.entities.yaml", "daily_metrics"),
        (SCHEMA / "176-schema-screener_price_tech_daily.entities.yaml", "screener_price_tech_daily"),
    ):
        entities = {e["id"]: e for e in yaml.safe_load(path.read_text())["entities"]}
        definition = entities[f"sigmarail.mart.{table}.{column}"]["definition"]
        assert "split-adjusted" in definition and "closeadj" not in definition, (table, column)
    fields = json.loads(
        (ROOT / "packages" / "sigmarail-spec" / "src" / "sigmarail_spec" / "data" / "fields.json").read_text()
    )
    tables = {"daily_metrics", "screener_price_tech_daily"}  # weekly_metrics' own 52-week columns are not #222's
    rows = [f for f in fields["fields"] if f["name"] == column and f["table"] in tables]
    assert {f["table"] for f in rows} == tables
    for f in rows:
        assert "split-adjusted" in f["description"] and "closeadj" not in f["description"], f["table"]
