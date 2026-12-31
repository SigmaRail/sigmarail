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

The other cases have an entry and its attached stop in one bar: an add that raised the stop,
trading at the close (ADR 0096, #1545), and a first entry, trading at the close and at the open
(#1552).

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


def _prices(sessions=SESSIONS, bars=BARS) -> list[dict]:
    return [{"ticker": TICKER, "date": day, "open": float(o), "high": float(h), "low": float(lo), "close": float(c),
             "volume": 1_000_000.0, "closeadj": float(c), "closeunadj": float(c)}
            for day, (o, h, lo, c) in zip(sessions, bars)]


def _run_case(pytestconfig, ch, tmp_path, database, bars, package, name) -> dict:
    """The run's artifact, over ``bars`` from D0 in their own database."""
    assert ch is not None, "requires --sigmarail-clickhouse"
    sessions = SESSIONS[:len(bars)]
    seed_database(ch, database, _prices(sessions, bars), tickers=[{
        "table": "SEP", "permaticker": "SYN9003", "ticker": TICKER, "isdelisted": "N",
        "firstpricedate": sessions[0], "lastpricedate": sessions[-1]}])
    package_hash = parse_run_package(package).package_hash
    artifact = run_v3_package(
        pytestconfig=pytestconfig, ch=ch, tmp_path=tmp_path, database=database, package=package,
        package_hash=package_hash, job_id=database.replace("_", "-"), strategy_id=name).artifact
    assert artifact["run_package"]["package"] == package_hash
    return artifact


def _orders(artifact) -> list[tuple]:
    return [(o["order_type"], o["quantity"], o["stop"], o["status"], o["fill_quantity"], o["fill_price"])
            for o in artifact["orders"]]


def _fills(orders) -> list[tuple]:
    return [(e["fill_quantity"], e["time"]) for o in orders for e in o["events"] if e["fill_quantity"]]


def _held(artifact, sessions) -> list[int]:
    return [session_record(artifact, day)["positions"].get(TICKER, {"quantity": 0})["quantity"] for day in sessions]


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


ADD_DATABASE = "sigmarail_v3_add_and_stop"
ADD_SESSIONS = SESSIONS[:4]
#: D0 decides the entry, D1 fills it and decides the add, D2 fills the add and reaches its stop.
ADD_BARS = [(100, 101, 99, 100), (100, 104, 99, 104), (101.5, 108, 101, 103), (103, 104, 102, 103)]
#: The buy stop and the attached stop each session's decision reads.
ADD_LEVELS = [(101.0, 90.0), (106.0, 102.0), (110.0, 95.0), (110.0, 95.0)]


def add_strategy() -> dict:
    """20% through the buy stop at a close of 100 or less, 40% at a close of 104 or more, else out."""
    doc = strategy()
    doc["name"] = "An add that raises the stop"
    doc["schedule"] = {"decide": "at_close"}
    doc["params"] = {}
    fields = doc["universe"]["query"]["fields"]
    fields["stop_raw"] = {"type": "as_raw", "of": ref("row", "low_5d")}
    close = ref("row", "closeunadj")
    enter = {"type": "lte", "left": close, "right": lit(100)}
    add = {"type": "gte", "left": close, "right": lit(104)}
    doc["portfolio"]["rules"] = [
        {"id": name, "label": label, "when": when, "then": [{"type": "target_weight", "weight": lit(weight)}]}
        for name, label, when, weight in (
            ("p_enter", "Enter", enter, 0.2), ("p_add", "Add", add, 0.4),
            ("p_exit", "Exit", {"type": "not", "item": {"type": "any", "items": [enter, add]}}, 0))]
    doc["execution"]["rules"][0]["then"][0]["attach_stop"] = ref("row", "stop_raw")
    return doc


def add_package(database=ADD_DATABASE, bars=ADD_BARS, levels=ADD_LEVELS) -> dict:
    doc = add_strategy()
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": list(doc["universe"]["query"]["fields"]),
               "members": {day: [{"ticker": TICKER, "closeunadj": float(bar[3]), "pivot_raw": buy, "stop_raw": stop}]
                           for day, bar, (buy, stop) in zip(ADD_SESSIONS, bars, levels)}}
    return build_run_package(doc, {}, {**RUN_SPEC, "end": ADD_SESSIONS[-1],
                                       "data_snapshot": f"clickhouse:{database}.daily_prices"}, capture)


def test_an_add_and_the_stop_it_raises_fill_in_one_bar_before_the_decision(pytestconfig, sigmarail_clickhouse_service,
                                                                           tmp_path):
    """#1545, ADR 0096 rule 5: D2's bar fills the add at 106 and its low of 101 reaches the add's
    stop at 102, so the raised stop sells all 379 shares in D2, before D2's decision to exit."""
    artifact = _run_case(pytestconfig, sigmarail_clickhouse_service, tmp_path, ADD_DATABASE, ADD_BARS, add_package(),
                         "add-raises-the-stop")
    assert artifact["decide"] == "at_close"

    # 20% of 100,000 at the 101 stop is 198 shares. At D1's close the account is worth
    # 100,000 - 198 x 101 + 198 x 104 = 100,594; 40% of it at the 106 stop is 379, so 181 more.
    # No order is a market sale: the shares are sold once, by the add's stop.
    assert _orders(artifact) == [
        ("stop_day", 198, pytest.approx(101.0), "filled", 198, pytest.approx(101.0)),
        ("protective_stop", -198, pytest.approx(90.0), "canceled", 0, None),
        ("stop_day", 181, pytest.approx(106.0), "filled", 181, pytest.approx(106.0)),
        ("protective_stop", -379, pytest.approx(102.0), "filled", -379, pytest.approx(102.0)),
    ], artifact["orders"]
    add, raised = artifact["orders"][2:]
    assert (raised["entry_order_id"], raised["assumed_fill"]) == (add["order_id"], True)
    assert _fills([add, raised]) == [(181, f"{ADD_SESSIONS[2]}T16:00:00"), (-379, f"{ADD_SESSIONS[2]}T16:00:00")]

    # D2's rules exit (its close is 103), but the decision sees no shares, so it orders nothing.
    decisions = {d["session"]: d for d in artifact["decisions"]}
    assert [len(decisions[day]["intents"]) for day in ADD_SESSIONS] == [1, 1, 0, 0]
    assert not any(decisions[day]["skipped"] for day in ADD_SESSIONS)
    assert _held(artifact, ADD_SESSIONS) == [0, 198, 0, 0]
    # 100,000 - 198 x 101 - 181 x 106 + 379 x 102 = 99,474.
    assert session_record(artifact, ADD_SESSIONS[2])["cash"] == pytest.approx(99474.0, abs=0.005)


FIRST_DATABASE = "sigmarail_v3_first_entry_stop"
#: D0 decides the entry; D1 fills it, reaches its stop, and closes where the rules exit.
FIRST_BARS = [(100, 101, 99, 100), (100, 104, 94, 103), (103, 104, 102, 103), (103, 104, 102, 103)]
FIRST_LEVELS = [(101.0, 95.0), (110.0, 95.0), (110.0, 95.0), (110.0, 95.0)]


def test_a_first_entry_and_its_stop_fill_in_one_bar_before_the_decision(pytestconfig, sigmarail_clickhouse_service,
                                                                        tmp_path):
    """#1552, ADR 0096 rule 5: D1's bar fills the entry at 101 and its low of 94 reaches the
    attached stop at 95, so the stop sells the 198 shares in D1, before D1's decision to exit."""
    artifact = _run_case(pytestconfig, sigmarail_clickhouse_service, tmp_path, FIRST_DATABASE, FIRST_BARS,
                         add_package(FIRST_DATABASE, FIRST_BARS, FIRST_LEVELS), "first-entry-stopped")
    assert artifact["decide"] == "at_close"

    # 20% of 100,000 at the 101 stop is 198 shares. There is no market sale: the stop sold them.
    # D1 closed at 103, over the stop, so its bar can't say which came first: assumed.
    assert _orders(artifact) == [
        ("stop_day", 198, pytest.approx(101.0), "filled", 198, pytest.approx(101.0)),
        ("protective_stop", -198, pytest.approx(95.0), "filled", -198, pytest.approx(95.0)),
    ], artifact["orders"]
    entry, stop = artifact["orders"]
    assert (stop["entry_order_id"], stop["assumed_fill"]) == (entry["order_id"], True)
    assert _fills([entry, stop]) == [(198, f"{SESSIONS[1]}T16:00:00"), (-198, f"{SESSIONS[1]}T16:00:00")]

    # D1's rules exit, but the decision sees no shares, so it orders nothing.
    decisions = {d["session"]: d for d in artifact["decisions"]}
    assert [len(decisions[day]["intents"]) for day in ADD_SESSIONS] == [1, 0, 0, 0]
    assert not any(decisions[day]["skipped"] for day in ADD_SESSIONS)
    assert _held(artifact, ADD_SESSIONS) == [0, 0, 0, 0]
    # 100,000 - 198 x 101 + 198 x 95 = 98,812, from D1 on.
    assert [session_record(artifact, day)["cash"] for day in ADD_SESSIONS] == [
        pytest.approx(cash, abs=0.005) for cash in (100000.0, 98812.0, 98812.0, 98812.0)]


OPEN_DATABASE = "sigmarail_v3_first_entry_stop_open"
#: D1 fills the entry at the 105 pivot and reaches its stop at 99.75; D2 stays under the pivot.
OPEN_BARS = [(100, 101, 99, 100), (100, 106, 98, 102), (102, 104, 101, 103)]


def test_before_the_open_the_next_decision_sees_a_first_entry_its_own_bar_stopped_as_sold(
        pytestconfig, sigmarail_clickhouse_service, tmp_path):
    """#1552 under before_open: LEAN runs D2's decision ahead of D2's scan of the open orders, so
    D1's stop has to fill in D1 (ADR 0028 rule 4) for D2's decision to see the shares sold."""
    doc = strategy()
    capture = {"kind": "sigmarail.universe_capture", "version": 1, "fields": list(doc["universe"]["query"]["fields"]),
               "members": {day: [{"ticker": TICKER, "closeunadj": float(bar[3]), "pivot_raw": PIVOT}]
                           for day, bar in zip(SESSIONS[:2], OPEN_BARS)}}
    package = build_run_package(doc, {}, {**RUN_SPEC, "end": SESSIONS[2],
                                          "data_snapshot": f"clickhouse:{OPEN_DATABASE}.daily_prices"}, capture)
    artifact = _run_case(pytestconfig, sigmarail_clickhouse_service, tmp_path, OPEN_DATABASE, OPEN_BARS, package,
                         "first-entry-stopped-open")
    assert artifact["decide"] == "before_open"

    # Half of 100,000 at 105 is 476 shares. Sold at 99.75 they leave 97,501, and D2's decision,
    # flat, enters with half of that at 105: 464.
    assert _orders(artifact) == [
        ("stop_day", 476, pytest.approx(105.0), "filled", 476, pytest.approx(105.0)),
        ("protective_stop", -476, pytest.approx(99.75), "filled", -476, pytest.approx(99.75)),
        ("stop_day", 464, pytest.approx(105.0), "pending", 0, None),
    ], artifact["orders"]
    entry, stop = artifact["orders"][:2]
    assert (stop["entry_order_id"], stop["assumed_fill"]) == (entry["order_id"], True)
    assert _fills([entry, stop]) == [(476, f"{SESSIONS[1]}T16:00:00"), (-476, f"{SESSIONS[1]}T16:00:00")]
    assert _held(artifact, SESSIONS[1:3]) == [0, 0]
    assert session_record(artifact, SESSIONS[1])["cash"] == pytest.approx(97501.0, abs=0.005)
