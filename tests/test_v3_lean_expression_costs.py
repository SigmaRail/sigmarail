"""Expression run costs in the real LEAN engine (ADR 0046; issue #174).

The run states version 2 costs: a 1%-of-volume fill limit, a square-root impact slippage on
participation, $1 a order and an SEC-style fee on sells. The Universe rows and the fields the
costs read travel in the capture (ADR 0014); the bars are synthetic.

* D1: the entry orders 500 shares at the open; the limit (1% of 30,000) fills 300, and the
  rest expires, so ``order.last_status`` reads ``partial`` at D2's decision.
* D2: a rule reading ``partial`` tops the position up; the limit is now 1,000 and it fills.
* D3: a rule reading ``filled`` exits; the sell pays the fee on its notional.

Run with ``SIGMARAIL_LEAN_SMOKE=1 pytest --sigmarail-clickhouse tests/test_v3_lean_expression_costs.py``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sigmarail_lab.v3.run_package import build_run_package, parse_run_package
from tests.support.lean_v3 import run_v3_package, seed_database, trade_at_the_open

pytestmark = pytest.mark.skipif(
    os.environ.get("SIGMARAIL_LEAN_SMOKE") != "1",
    reason="set SIGMARAIL_LEAN_SMOKE=1 to run the Docker-backed LEAN example test",
)

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "sigmarail_v3_expression_costs"
TICKER = "SYNEC"
SESSIONS = ["2024-12-02", "2024-12-03", "2024-12-04", "2024-12-05", "2024-12-06"]
#: (open, high, low, close) for D0..D4.
BARS = [(100, 101, 99, 100), (100, 101, 99, 100), (102, 103, 101, 102), (104, 105, 103, 104), (104, 105, 103, 104)]
ADV_DOLLARS = 5_000_000.0
#: Shares of volume in the row each decision reads: 1% of it is the fill limit.
VOLUME = {SESSIONS[0]: 30_000.0, SESSIONS[1]: 100_000.0, SESSIONS[2]: 100_000.0, SESSIONS[3]: 100_000.0}


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def mul(a, b):
    return {"type": "mul", "left": a, "right": b}


COSTS = {
    "schema_version": 2,
    "max_fill_quantity": mul(lit(0.01), ref("row", "avg_vol_20d")),
    "slippage_bps": {"type": "add", "left": lit(2), "right": mul(lit(50), {
        "type": "pow", "exponent": lit(0.5),
        "base": {"type": "div", "left": mul(ref("fill", "ordered_quantity"), ref("fill", "price")),
                 "right": ref("row", "adv20_dollar")}})},
    "commission": lit(1),
    "fees": {"type": "if", "when": {"type": "eq", "left": ref("fill", "side"), "right": lit("sell")},
             "then": mul(lit(0.0000278), ref("fill", "notional")), "otherwise": lit(0)},
}
RUN_SPEC = {
    "start": SESSIONS[0], "end": SESSIONS[-1], "cash": 100000.0, "benchmark": TICKER,
    "data_snapshot": f"clickhouse:{DATABASE}.daily_prices", "costs": COSTS,
    "brokerage": {"model": "default", "account_type": "cash"},
}


def strategy() -> dict:
    doc = trade_at_the_open(json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text()))
    doc["name"] = "Expression costs"
    doc["params"] = {"target": {"type": "number", "value": 0.5, "min": 0.0, "max": 1.0}}
    doc["universe"]["query"]["where"] = {"type": "eq", "left": ref("row", "ticker"), "right": lit(TICKER)}
    doc["portfolio"]["allocation"].update({"max_weight": lit(1), "max_exposure": lit(1)})
    status = lambda value: {"type": "eq", "left": ref("order", "last_status"), "right": lit(value)}  # noqa: E731
    is_open = ref("pos", "is_open")
    half = [{"type": "target_weight", "weight": ref("param", "target")}]
    doc["portfolio"]["rules"] = [
        {"id": "p_enter", "label": "Enter once", "when": {"type": "all", "items": [{"type": "not", "item": is_open}, status("none")]},
         "then": half},
        {"id": "p_top_up", "label": "Top up after a partial fill",
         "when": {"type": "all", "items": [is_open, status("partial")]}, "then": half},
        {"id": "p_exit", "label": "Exit once filled", "when": {"type": "all", "items": [is_open, status("filled")]},
         "then": [{"type": "exit"}]},
    ]
    return doc


def _prices() -> list[dict]:
    return [{"ticker": TICKER, "date": day, "open": float(o), "high": float(h), "low": float(lo), "close": float(c),
             "volume": 1_000_000.0, "closeadj": float(c), "closeunadj": float(c)}
            for day, (o, h, lo, c) in zip(SESSIONS, BARS)]


def _bps(ordered: int, price: float) -> float:
    return 2 + 50 * ((ordered * price / ADV_DOLLARS) ** 0.5)


def test_expression_costs_cap_slip_and_charge_each_fill(pytestconfig, sigmarail_clickhouse_service, tmp_path):
    ch = sigmarail_clickhouse_service
    assert ch is not None, "requires --sigmarail-clickhouse"
    seed_database(ch, DATABASE, _prices(), tickers=[{
        "table": "SEP", "permaticker": "SYN9004", "ticker": TICKER, "isdelisted": "N",
        "firstpricedate": SESSIONS[0], "lastpricedate": SESSIONS[-1]}])

    doc = strategy()
    capture = {
        "kind": "sigmarail.universe_capture", "version": 1, "fields": list(doc["universe"]["query"]["fields"]),
        "members": {day: [{"ticker": TICKER}] for day in SESSIONS[:-1]},
        "cost_fields": ["adv20_dollar", "avg_vol_20d"],
        "cost_rows": {day: {TICKER: {"adv20_dollar": ADV_DOLLARS, "avg_vol_20d": VOLUME[day]}} for day in SESSIONS[:-1]},
    }
    package = build_run_package(doc, {}, RUN_SPEC, capture)
    package_hash = parse_run_package(package).package_hash
    artifact = run_v3_package(pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=DATABASE, package=package,
                              package_hash=package_hash, job_id="sigmarail-v3-expression-costs",
                              strategy_id="expression-costs").artifact

    entry, top_up, exit_ = artifact["orders"]
    # D1: 500 ordered, 1% of 30,000 = 300 filled at the open plus the impact; the rest expired.
    assert (entry["quantity"], entry["fill_quantity"], entry["status"]) == (500, 300, "canceled")
    assert entry["fill_price"] == pytest.approx(100 * (1 + _bps(500, 100) / 1e4))
    # D2's decision read partial and topped up: equity 100,000 - 300 x fill - 1 + 300 x 100.
    equity = 100000 - 300 * entry["fill_price"] - 1 + 300 * 100
    shares = int(0.5 * equity / 100) - 300
    assert (top_up["submitted_for"], top_up["quantity"], top_up["fill_quantity"]) == (SESSIONS[2], shares, shares)
    assert top_up["fill_price"] == pytest.approx(102 * (1 + _bps(shares, 102) / 1e4))
    # D3: the exit sells everything at the open less the impact, and pays the sell fee.
    held = 300 + shares
    assert (exit_["submitted_for"], exit_["quantity"], exit_["fill_quantity"]) == (SESSIONS[3], -held, -held)
    assert exit_["fill_price"] == pytest.approx(104 * (1 - _bps(held, 104) / 1e4))
    assert exit_["fees"] == pytest.approx(1 + 0.0000278 * held * 104)
    assert entry["fees"] == pytest.approx(1.0) and top_up["fees"] == pytest.approx(1.0)
    # The record carries each term's dollars per fill, for the report's totals.
    assert exit_["events"][-1]["costs"]["fees"] == pytest.approx(0.0000278 * held * 104)
