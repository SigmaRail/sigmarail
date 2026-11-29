"""SPY buy-and-hold reference, Case 1, in the real LEAN engine (milestone M1, issue #33).

The acceptance test is docs/architecture/reference/spy-buy-and-hold.md. LEAN reads
SPY bars the same way as the LEAN smoke: the custom image's ClickHouseDataProvider
queries ``daily_prices`` over ClickHouse HTTP and serves raw (``closeunadj``) bars.
This test seeds exactly the four reference bars into a separate database in the
disposable test ClickHouse, so the shared ``sigmarail_test`` data is untouched.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_spy_reference.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sigmarail_lab.v3.run_package import build_run_package, parse_run_package
from tests.support.lean_v3 import run_v3_package, seed_database, session_record

pytestmark = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN reference test",
)

DATABASE = "sigmarail_v3_spy_reference"
SPY_DOCUMENT = Path(__file__).resolve().parents[1] / "packages" / "sigmarail-spec" / "examples" / "v3" / "spy-buy-and-hold.json"

# Reference prices (raw). D0..D3 are consecutive NYSE sessions.
D0, D1, D2, D3 = "2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05"
BARS = {
    D0: (500.00, 500.00),
    D1: (502.00, 505.00),
    D2: (506.00, 504.00),
    D3: (503.00, 508.00),
}

RUN_SPEC = {
    "start": D0,
    "end": D3,
    "cash": 100000.0,
    "benchmark": "SPY",
    "data_snapshot": f"clickhouse:{DATABASE}.daily_prices",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}


def _reference_prices() -> list[dict]:
    """The four reference bars. SPY had no split or dividend in the window, so every
    Sharadar basis (``close``, ``closeadj``, ``closeunadj``) equals the traded price."""
    return [
        {"ticker": "SPY", "date": day, "open": o, "high": max(o, c), "low": min(o, c),
         "close": c, "volume": 1000000.0, "closeadj": c, "closeunadj": c}
        for day, (o, c) in BARS.items()
    ]


def test_spy_buy_and_hold_case_1_in_lean(request, pytestconfig, sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(ch, DATABASE, _reference_prices())

    strategy = json.loads(SPY_DOCUMENT.read_text(encoding="utf-8"))
    # ADR 0014: the Universe rows for every decision date travel in the run package.
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
               "members": {day: [{"ticker": "SPY"}] for day in (D0, D1, D2)}}
    package = build_run_package(strategy, {"target": 0.95}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash

    run = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE,
        package=package, package_hash=package_hash, job_id="sigmarail-v3-spy", strategy_id="spy-buy-and-hold",
    )
    artifact, engine_text = run.artifact, run.engine_log

    assert f"SigmaRail v3 run package {package_hash}" in engine_text
    # Bars came from the seeded database through the custom ClickHouse provider.
    assert f"db={DATABASE}" in engine_text, engine_text[-12000:]
    assert "ClickHouseDataProvider.Fetch(): cache MISS live ClickHouse SPY" in engine_text, engine_text[-12000:]
    assert artifact["run_package"]["package"] == package_hash
    assert [s["session"] for s in artifact["sessions"]] == [D0, D1, D2, D3]

    # Decisions: D0 has no completed prior session; D1 buys; D2 and D3 hold.
    decisions = {d["session"]: d for d in artifact["decisions"]}
    assert decisions[D0]["skipped"] is True
    assert [i["quantity"] for i in decisions[D1]["intents"]] == [190]
    assert decisions[D1]["intents"][0]["reason"]["target_quantity"] == 190
    # The five-slot runtime decided it: Portfolio rule p1 matched, allocation gave 0.95.
    slots = {r["session"]: r for r in artifact["slot_records"]}
    assert slots[D1]["portfolio"][0]["rules"][0] == {**slots[D1]["portfolio"][0]["rules"][0], "id": "p1", "status": "matched"}
    assert slots[D1]["allocation"]["targets"] == {"SPY": 0.95}
    assert slots[D2]["portfolio"][0]["rules"][0]["status"] == "false"
    assert [e["rules"][0]["id"] for e in slots[D1]["execution"]] == ["e1"]
    assert decisions[D2]["intents"] == [] and decisions[D3]["intents"] == []

    # Exactly one order, filled at D1's open, with zero stated fees.
    orders = artifact["orders"]
    assert len(orders) == 1, orders
    order = orders[0]
    assert order["status"] == "filled", order
    assert order["submitted_for"] == D1
    assert order["fill_quantity"] == 190
    assert order["fill_price"] == pytest.approx(502.00, abs=1e-9)
    assert order["fees"] == 0.0

    expected = {
        D0: (100000.00, 0, 100000.00),
        D1: (4620.00, 190, 100570.00),
        D2: (4620.00, 190, 100380.00),
        D3: (4620.00, 190, 101140.00),
    }
    for day, (cash, quantity, equity) in expected.items():
        session = session_record(artifact, day)
        spy = session["positions"]["SPY"]
        assert session["cash"] == pytest.approx(cash, abs=0.005), (day, session)
        assert spy["quantity"] == quantity, (day, session)
        assert session["equity"] == pytest.approx(equity, abs=0.005), (day, session)
        assert session["total_fees"] == 0.0
        # Cash + position value reconciles to equity within $0.01, without balancing entries.
        assert spy["close_session"] == day
        assert abs(session["cash"] + spy["quantity"] * spy["close"] - session["equity"]) <= 0.01, (day, session)
