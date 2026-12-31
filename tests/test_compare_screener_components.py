"""The comparison of the present screener table with its component tables (#1682)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail_spec.lang.point_in_time import shipped_transforms

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compare-screener-components.py"
_spec = importlib.util.spec_from_file_location("compare_screener_components", SCRIPT)
comparison = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(comparison)

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(25)]
CORE = "rs_rating Nullable(Float64)"
SPLIT = "close Nullable(Float64), high Nullable(Float64), sma50d Nullable(Float64), adv20_dollar Nullable(Float64)"
RETURN = "closeadj Nullable(Float64)"


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    """Each component has the key it must declare before the switch goes on."""
    for table in ("screener_core_daily", "screener_split_prices_daily", "daily_total_return"):
        monkeypatch.setitem(shipped_transforms()[table], "key", ["permaticker", "date"])


def _setup(last_close: float) -> str:
    """AAA and BBB rise a point a day. ``last_close`` is AAA's last close in the split-price component."""
    def rows(values):
        return ",".join(f"('{t}','{d}',{values(t, base + i, d)},now())"
                        for t, base in (("AAA", 100), ("BBB", 50)) for i, d in enumerate(DAYS))

    def split(t, c, d):
        return f"{last_close if (t, d) == ('AAA', DAYS[-1]) else c},{c + 1},{c - 5},{c * 1000}"

    tables = {
        "screener_price_tech_daily": (f"{CORE}, {SPLIT}, {RETURN}",
                                      lambda t, c, d: f"90,{c},{c + 1},{c - 5},{c * 1000},{c / 2}"),
        "screener_core_daily": (CORE, lambda t, c, d: "90"),
        "screener_split_prices_daily": (SPLIT, split),
        "daily_total_return": (RETURN, lambda t, c, d: f"{c / 2}"),
    }
    return "".join(
        f"CREATE TABLE {name} (ticker String, date Date, {columns}, lastupdated DateTime, "
        f"permaticker String DEFAULT if(ticker = 'AAA', '1', '2')) "
        f"ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date); INSERT INTO {name} (* EXCEPT permaticker) VALUES {rows(values)};"
        for name, (columns, values) in tables.items())


class _Local:
    """The driver's ``query``, answered by ``clickhouse local``; the time and memory are made up."""

    def __init__(self, last_close: float) -> None:
        self.setup = _setup(last_close)

    def query(self, sql, parameters, settings):
        args = [f"--param_{k}={v}" for k, v in parameters.items()]
        done = subprocess.run(["clickhouse", "local", "--multiquery", *args, "--query",
                               f"{self.setup} {sql} FORMAT JSONCompactEachRow"], capture_output=True, text=True,
                              timeout=120, stdin=subprocess.DEVNULL, check=False)
        assert done.returncode == 0, done.stderr[-2000:]
        return SimpleNamespace(result_rows=[json.loads(line) for line in done.stdout.splitlines()],
                               summary={"elapsed_ns": "250000000", "memory_usage": "3000000"})


def test_equal_tables_compare_equal():
    lines, equal = comparison.compare(_Local(last_close=124), DAYS[-2], DAYS[-1])
    assert equal
    cost = "present 0.250 s 3 MB, components 0.250 s 3 MB"
    assert lines == [f"2024-01-24 to 2024-01-25  {name}, {kind}: 4 rows, equal (4 from components); {cost}"
                     for name in ("screen", "look-back", "all three") for kind in ("members", "values")]


def test_a_different_close_is_reported():
    """At 1, AAA's last close is under its average, so each query loses that row."""
    lines, equal = comparison.compare(_Local(last_close=1), DAYS[-2], DAYS[-1])
    assert not equal
    assert [line.split(": ")[1].split(";")[0] for line in lines] == ["4 rows, DIFFERENT (3 from components)"] * 6
