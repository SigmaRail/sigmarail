"""A buy stop at the 5-day high, in the real LEAN engine (ADR 0028, 0050; issue #169).

A simple Minervini-style variant: enter half the account through the pivot with a buy stop
for the day, carry a protective stop 5% under it, and send every sell to the open (ADR 0050's
recipe). The bars are synthetic and the Universe rows travel in the capture (ADR 0014), so
the pivot (``as_raw`` of ``high_5d``, ADR 0043) is a stated 105.

* D1: the stop at 105 rests for the day; the high is 103, so it expires before D2's decision.
* D2: placed again; the bar opens at 104 and trades through 105, so it fills at 105. The
  protective stop at 99.75 rests from then on.
* D4: the bar opens at 101 and its low reaches 98, so the protective stop fills at 99.75.
* D5, D6: the strategy is flat again and places the entry again; neither bar reaches 105.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_resting_orders.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sigmarail_lab.v3.run_package import build_run_package, parse_run_package
from tests.support.lean_v3 import run_v3_package, seed_database, session_record, trade_at_the_open

pytestmark = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN example test",
)

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "sigmarail_v3_resting_orders"
TICKER = "SYNRS"
SESSIONS = ["2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05", "2024-12-06", "2024-12-09", "2024-12-10"]
#: (open, high, low, close) for D0..D6.
BARS = [(100, 101, 99, 100), (100, 103, 99, 102), (104, 108, 103, 107), (107, 109, 104, 108),
        (101, 102, 98, 99), (99, 100, 98, 99), (99, 100, 98, 99)]
PIVOT = 105.0

RUN_SPEC = {
    "start": SESSIONS[0], "end": SESSIONS[-1], "cash": 100000.0, "benchmark": TICKER,
    "data_snapshot": f"clickhouse:{DATABASE}.daily_prices",
    "costs": {"commission_per_share": 0, "commission_minimum": 0, "slippage_bps": 0},
    "brokerage": {"model": "default", "account_type": "cash"},
}


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def side_is(side):
    return {"type": "eq", "left": ref("order", "side"), "right": lit(side)}


def strategy() -> dict:
    doc = trade_at_the_open(json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text()))
    doc["name"] = "Buy stop at the 5-day high"
    doc["params"] = {"target": {"type": "number", "value": 0.5, "min": 0.0, "max": 1.0}}
    fields = doc["universe"]["query"]["fields"]
    fields["closeunadj"] = ref("row", "closeunadj")
    fields["pivot_raw"] = {"type": "as_raw", "of": ref("row", "high_5d")}
    doc["universe"]["query"]["where"] = {"type": "eq", "left": ref("row", "ticker"), "right": lit(TICKER)}
    doc["portfolio"]["allocation"].update({"max_weight": lit(1), "max_exposure": lit(1)})
    doc["execution"]["rules"] = [
        {"id": "e_buy", "label": "Buy through the pivot", "when": side_is("buy"),
         "then": [{"type": "order", "order_type": "stop", "session": "day", "stop": ref("row", "pivot_raw"),
                   "attach_stop": {"type": "mul", "left": ref("row", "pivot_raw"), "right": lit(0.95)}}]},
        {"id": "e_sell", "label": "Sell at the open", "when": side_is("sell"),
         "then": [{"type": "order", "order_type": "market", "session": "open"}]},
    ]
    return doc


def _prices() -> list[dict]:
    return [{"ticker": TICKER, "date": day, "open": float(o), "high": float(h), "low": float(lo), "close": float(c),
             "volume": 1_000_000.0, "closeadj": float(c), "closeunadj": float(c)}
            for day, (o, h, lo, c) in zip(SESSIONS, BARS)]


def test_a_buy_stop_expires_fills_at_the_pivot_and_its_protective_stop_fills(pytestconfig, sigmarail_clickhouse_service,
                                                                             tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(ch, DATABASE, _prices(), tickers=[{
        "table": "SEP", "permaticker": "SYN9003", "ticker": TICKER, "isdelisted": "N",
        "firstpricedate": SESSIONS[0], "lastpricedate": SESSIONS[-1]}])

    doc = strategy()
    fields = list(doc["universe"]["query"]["fields"])
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": fields,
               "members": {day: [{"ticker": TICKER, "closeunadj": float(bar[3]), "pivot_raw": PIVOT}]
                           for day, bar in zip(SESSIONS[:-1], BARS[:-1])}}
    package = build_run_package(doc, {}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash
    result = run_v3_package(pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE, package=package,
                            package_hash=package_hash, job_id="sigmarail-v3-resting-orders",
                            strategy_id="buy-stop-at-pivot")
    artifact = result.artifact
    assert artifact["run_package"]["package"] == package_hash

    orders = [(o["submitted_for"], o["order_type"], o["quantity"], o["status"], o["fill_price"], bool(o.get("expired")))
              for o in artifact["orders"]]
    # Half of 100,000 at the 105 stop is 476 shares; after the stop-out the account is
    # 100,000 - 476 x 105 + 476 x 99.75 = 97,501, and half of it at 105 is 464.
    assert orders == [
        (SESSIONS[1], "stop_day", 476, "canceled", None, True),
        (SESSIONS[2], "stop_day", 476, "filled", pytest.approx(105.0), False),
        (SESSIONS[2], "protective_stop", -476, "filled", pytest.approx(99.75), False),
        (SESSIONS[5], "stop_day", 464, "canceled", None, True),
        (SESSIONS[6], "stop_day", 464, "pending", None, False),
    ], artifact["orders"]
    entry = artifact["orders"][1]
    assert (entry["stop"], entry["attach_stop"]) == (pytest.approx(PIVOT), pytest.approx(99.75))
    assert not any(o.get("assumed_fill") for o in artifact["orders"])

    assert session_record(artifact, SESSIONS[2])["positions"][TICKER]["quantity"] == 476
    assert session_record(artifact, SESSIONS[4])["positions"].get(TICKER, {"quantity": 0})["quantity"] == 0
    assert session_record(artifact, SESSIONS[6])["cash"] == pytest.approx(97501.0, abs=0.005)
    # The protective stop rested at the attached price and belonged to the entry.
    protective = artifact["orders"][2]
    assert (protective["stop"], protective["entry_order_id"]) == (pytest.approx(99.75), entry["order_id"])
