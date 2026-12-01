"""The trend-template-breakout example in the real LEAN engine (design 7.3, strategy-editing PR 4).

The runtime scenario in ``tests/test_v3_examples_runtime.py`` feeds the example nine
sessions of one breakout name and checks the risk ladder: an entry sized from account
risk, the initial stop, the stop moved to breakeven at 2R once, a third sold at 3R once,
the rest sold on the stop with a 10-session cooldown, and no re-entry while cooling down.

This test replays the same sessions in LEAN. The bars are seeded into a separate database
in the disposable test ClickHouse, the Universe rows travel in the run package's capture
(ADR 0014), and the decisions LEAN's harness records must equal the ones the in-process
``StrategyRuntime`` makes on the same data.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_trend_breakout.py``.
"""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3.run_package import build_run_package, parse_run_package
from tests.support.lean_v3 import run_v3_package, seed_database, session_record
from tests.test_v3_examples_runtime import matched, run

pytestmark = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN example test",
)

DATABASE = "sigmarail_v3_trend_breakout"
TICKER = "SYNTB"
DOCUMENT = Path(__file__).resolve().parents[1] / "packages" / "sigmarail-spec" / "examples" / "v3" / "trend-template-breakout.json"

#: Nine consecutive NYSE sessions, D0..D8.
SESSIONS = [
    "2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05", "2024-12-06",
    "2024-12-09", "2024-12-10", "2024-12-11", "2024-12-12",
]
#: The runtime scenario's raw opens and closes.
OPENS = [100, 100, 103, 112, 115, 98, 101, 103, 104]
CLOSES = [100, 102, 111, 116, 99, 101, 103, 104, 105]
VOLUME = 1_000_000.0

RUN_SPEC = {
    "start": SESSIONS[0],
    "end": SESSIONS[-1],
    "cash": 100000.0,
    "benchmark": TICKER,
    "data_snapshot": f"clickhouse:{DATABASE}.daily_prices",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}


def _prices() -> list[dict]:
    """No split or dividend, so every Sharadar basis equals the traded price."""
    return [
        {"ticker": TICKER, "date": day, "open": float(o), "high": float(max(o, c)), "low": float(min(o, c)),
         "close": float(c), "volume": VOLUME, "closeadj": float(c), "closeunadj": float(c)}
        for day, o, c in zip(SESSIONS, OPENS, CLOSES)
    ]


def _row(close: float) -> dict:
    """The Universe row: a strong, liquid name with the breakout flag on every session."""
    return {"ticker": TICKER, "rs_rating": 92, "atr_14_pct": 2.5, "closeunadj": float(close),
            "breakout_signal": True, "price_above_sma50d": True}


def _runtime_trace(strategy: dict) -> tuple[list[dict], list[dict]]:
    """The in-process runtime's orders and risk matches, per session D1..D8."""
    days = [date.fromisoformat(d) for d in SESSIONS]
    bars = {d: {TICKER: (float(o), float(c))} for d, o, c in zip(days, OPENS, CLOSES)}
    rows = {d: [_row(c)] for d, c in zip(days, CLOSES)}
    rt, _, log = run(strategy, days, bars, rows)
    orders = [{s: q for s, q in entry["orders"].items()} for entry in log]
    risk = [matched(record, "risk", TICKER) for record in rt.records]
    return orders, risk


def test_trend_template_breakout_risk_ladder_in_lean(pytestconfig, sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(
        ch, DATABASE, _prices(),
        tickers=[{"table": "SEP", "permaticker": "SYN9002", "ticker": TICKER, "isdelisted": "N",
                  "firstpricedate": SESSIONS[0], "lastpricedate": SESSIONS[-1]}],
    )

    strategy = json.loads(DOCUMENT.read_text(encoding="utf-8"))
    fields = list(strategy["universe"]["query"]["fields"])
    # Each session decides on the previous session's rows, so the capture covers D0..D7.
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": fields,
               "members": {day: [_row(c)] for day, c in zip(SESSIONS[:-1], CLOSES[:-1])}}
    package = build_run_package(strategy, {}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash

    result = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE,
        package=package, package_hash=package_hash,
        job_id="sigmarail-v3-trend-breakout", strategy_id="trend-template-breakout",
    )
    artifact, engine_text = result.artifact, result.engine_log

    # It finished, on the seeded bars, with this run package.
    assert f"SigmaRail v3 run package {package_hash}" in engine_text
    assert f"db={DATABASE}" in engine_text, engine_text[-12000:]
    assert artifact["run_package"]["package"] == package_hash
    assert [s["session"] for s in artifact["sessions"]] == SESSIONS

    # LEAN's decisions, per session D1..D8.
    decisions = {d["session"]: d for d in artifact["decisions"]}
    slots = {r["session"]: r for r in artifact["slot_records"]}
    assert decisions[SESSIONS[0]]["skipped"] is True
    lean_orders = [{i["symbol"]: i["quantity"] for i in decisions[day]["intents"]} for day in SESSIONS[1:]]
    lean_risk = [matched(slots[day], "risk", TICKER) for day in SESSIONS[1:]]

    # The decision trace matches the runtime scenario.
    runtime_orders, runtime_risk = _runtime_trace(strategy)
    assert lean_orders == runtime_orders
    assert lean_risk == runtime_risk

    # And that trace is the risk ladder: entry 200, stop 95, breakeven at 2R, a third at 3R,
    # the rest on the stop, then no re-entry during the cooldown.
    assert lean_orders == [{TICKER: 200}, {}, {}, {TICKER: -66}, {TICKER: -134}, {}, {}, {}]
    assert lean_risk[:5] == [[], ["r1"], ["r2"], ["r3"], ["r0"]]
    assert all(matched(slots[day], "portfolio", TICKER) == [] for day in SESSIONS[5:])

    # Orders fill at the decision session's raw open, with zero stated fees.
    fills = [(o["submitted_for"], o["status"], o["fill_quantity"], o["fill_price"], o["fees"])
             for o in artifact["orders"]]
    assert fills == [
        (SESSIONS[1], "filled", 200, pytest.approx(100.0), 0.0),
        (SESSIONS[4], "filled", -66, pytest.approx(115.0), 0.0),
        (SESSIONS[5], "filled", -134, pytest.approx(98.0), 0.0),
    ], artifact["orders"]

    # Cash: 100,000 - 200 x 100 + 66 x 115 + 134 x 98.
    expected = {
        SESSIONS[1]: (80000.00, 200),
        SESSIONS[3]: (80000.00, 200),
        SESSIONS[4]: (87590.00, 134),
        SESSIONS[5]: (100722.00, 0),
        SESSIONS[8]: (100722.00, 0),
    }
    for day, (cash, quantity) in expected.items():
        session = session_record(artifact, day)
        position = session["positions"].get(TICKER, {"quantity": 0})
        assert session["cash"] == pytest.approx(cash, abs=0.005), (day, session)
        assert position["quantity"] == quantity, (day, session)
        assert session["total_fees"] == 0.0
