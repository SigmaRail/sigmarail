"""The example strategies run session by session through the v3 runtime (no LEAN).

Each scenario feeds a strategy a few sessions of synthetic data and checks the decisions
the reference document describes (docs/architecture/reference/example-strategies.md).
A simulated broker fills market-on-open orders at the next session's raw open.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "packages/sigmarail-spec/examples/v3"


def example(name: str) -> dict[str, Any]:
    return json.loads((EXAMPLES / f"{name}.json").read_text())


def days(n: int) -> list[date]:
    start = date(2025, 3, 3)
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


class Broker:
    """Holds cash and whole-share positions; fills pending orders at the session's open."""

    def __init__(self, cash: float, bars: dict[date, dict[str, tuple[float, float]]]):
        self.cash = cash
        self.bars = bars
        self.positions: dict[str, list[float]] = {}  # symbol -> [quantity, average price]
        self.pending: list[OrderState] = []
        self.last: dict[str, OrderState] = {}
        self.next_id = 1

    def open_session(self, day: date) -> None:
        for order in self.pending:
            price = self.bars[day][order.symbol][0]
            qty, avg = self.positions.get(order.symbol, [0, 0.0])
            new_qty = qty + order.quantity
            if order.quantity > 0:
                avg = (qty * avg + order.quantity * price) / new_qty
            self.cash -= order.quantity * price
            if new_qty:
                self.positions[order.symbol] = [new_qty, avg]
            else:
                self.positions.pop(order.symbol, None)
            self.last[order.symbol] = OrderState(order.order_id, order.symbol, order.quantity, "moo", "filled", day)
        self.pending = []

    def close(self, day: date, symbol: str) -> float:
        return self.bars[day][symbol][1]

    def equity(self, day: date) -> float:
        return self.cash + sum(q * self.close(day, s) for s, (q, _) in self.positions.items())

    def context(self, session: date, through: date, doc: dict[str, Any]) -> DecisionContext:
        return DecisionContext(
            session=session, data_through=through, strategy=doc, params={},
            cash=self.cash, equity=self.equity(through),
            bars={s: Bar(through, o, max(o, c), min(o, c), c, 1e6) for s, (o, c) in self.bars[through].items()},
            positions={s: Position(s, int(q), a) for s, (q, a) in self.positions.items()},
            open_orders=tuple(self.pending), last_orders=dict(self.last))

    def submit(self, intents, day: date) -> None:
        for i in intents:
            order = OrderState(self.next_id, i.symbol, i.quantity, "moo", "pending", day)
            self.next_id += 1
            self.pending.append(order)
            self.last[i.symbol] = order


def run(doc: dict[str, Any], sessions: list[date], bars, rows_by_day, cash: float = 100_000.0, others=None):
    """Decide each session on the previous session's data; return the runtime and a log."""
    fields = list(doc["universe"]["query"]["fields"])
    capture = Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": fields,
        "members": {d.isoformat(): rows for d, rows in rows_by_day.items()},
        "others": {d.isoformat(): o for d, o in (others or {}).items()},
    })
    rt = StrategyRuntime(doc, {}, capture, initial_cash=cash)
    broker = Broker(cash, bars)
    log = []
    for i in range(1, len(sessions)):
        session, through = sessions[i], sessions[i - 1]
        intents = rt.decide(broker.context(session, through, doc))
        broker.submit(intents, session)
        broker.open_session(session)
        log.append({"session": session, "orders": {x.symbol: x.quantity for x in intents},
                    "held": {s: int(q) for s, (q, _) in broker.positions.items()}})
    return rt, broker, log


def matched(record: dict[str, Any], slot: str, symbol: str) -> list[str]:
    """Rules that matched for ``symbol``, including Risk passes that set a stop first."""
    for trace in record.get(slot, []):
        if trace.get("symbol") == symbol:
            passes = [*trace.get("stop_passes", []), trace]
            ids = [r["id"] for p in passes for r in p["rules"] if r["status"] == "matched"]
            return list(dict.fromkeys(ids))
    return []


# ----- trend-template-breakout: sizing from risk, the stop ladder and a cooldown ---------


def test_trend_template_breakout_risk_ladder():
    doc = example("trend-template-breakout")
    sessions = days(9)
    closes = [100, 102, 111, 116, 99, 101, 103, 104, 105]
    opens = [100, 100, 103, 112, 115, 98, 101, 103, 104]
    bars = {d: {"AAA": (o, c)} for d, o, c in zip(sessions, opens, closes)}
    rows = {d: [{"ticker": "AAA", "rs_rating": 92, "atr_14_pct": 2.5, "closeunadj": c,
                 "breakout_signal": True, "price_above_sma50d": True}] for d, c in zip(sessions, closes)}
    rt, broker, log = run(doc, sessions, bars, rows)
    orders = [entry["orders"].get("AAA", 0) for entry in log]
    risk = [matched(rec, "risk", "AAA") for rec in rt.records]
    # Size: $100,000 x 1% risk / ($100 x 2.5% ATR x 2) = 200 shares.
    assert orders[0] == 200
    # Initial stop 95; at 111 R = 2.2, so the stop moves to breakeven (once).
    assert risk[1] == ["r1"] and risk[2] == ["r2"]
    # At 116 R = 3.2: sell a third, floor(200 x 0.33) = 66 shares (once).
    assert risk[3] == ["r3"] and orders[3] == -66
    # The close of 99 is below the breakeven stop: sell the rest and cool down.
    assert risk[4] == ["r0"] and orders[4] == -134
    # The breakout flag stays on, but the cooldown blocks re-entry.
    assert orders[5:] == [0, 0, 0]
    assert all(matched(rec, "portfolio", "AAA") == [] for rec in rt.records[5:])
    # Shares held after each session, as in docs/architecture/reference/trend-template-breakout.md.
    assert [entry["held"].get("AAA", 0) for entry in log] == [200, 200, 200, 134, 0, 0, 0, 0]
    # Bought 200 at 100, sold 66 at 115 and 134 at 98: the session opens after each decision.
    assert broker.cash == 100_000 - 200 * 100 + 66 * 115 + 134 * 98 == 100_722
    assert broker.equity(sessions[-1]) == 100_722
    # The insight's confidence (rs_rating / 100) is emitted, but nothing downstream reads it.
    assert rt.records[0]["alpha"][0]["rules"][0]["effects"][0]["confidence"] == 0.92


# ----- pullback-in-uptrend: volatility sizing, recovery and time exits, no churn -----------


def test_pullback_in_uptrend_exits_and_does_not_churn():
    doc = example("pullback-in-uptrend")
    sessions = days(9)
    bars = {d: {"AAA": (100.0, 100.0), "BBB": (40.0, 40.0)} for d in sessions}

    def row(ticker, perf_5d, vs_sma20, atr_pct):
        return {"ticker": ticker, "perf_5d": perf_5d, "price_vs_sma20": vs_sma20, "atr_14_pct": atr_pct}

    rows = {d: [row("AAA", -0.08, 95.0, 3.0), row("BBB", -0.06, 101.0 if i >= 2 else 96.0, 5.0)]
            for i, d in enumerate(sessions)}
    _, _, log = run(doc, sessions, bars, rows)
    # AAA (ATR 3%) gets 12% = 120 shares; BBB (ATR 5%) gets 6% = 150 shares.
    assert log[0]["orders"] == {"AAA": 120, "BBB": 150}
    # BBB recovers above its 20-day average and is sold; it is not bought back.
    assert log[2]["orders"] == {"BBB": -150}
    # AAA is sold after hold_days (5) sessions, and is not bought back either.
    assert log[6]["orders"] == {"AAA": -120}
    assert all(entry["orders"] == {} for i, entry in enumerate(log) if i not in (0, 2, 6))


# ----- liquid-rs-leaders: capped allocation and a leader that leaves the universe ----------


def test_liquid_rs_leaders_replaces_a_name_that_left():
    doc = example("liquid-rs-leaders")
    sessions = days(4)
    names = [f"N{i:02d}" for i in range(12)]
    bars = {d: {s: (20.0, 20.0) for s in names} for d in sessions}
    rs = {s: 98 - i for i, s in enumerate(names)}
    rows, others = {}, {}
    for i, d in enumerate(sessions):
        members = [s for s in names if not (i >= 1 and s == "N00")]
        rows[d] = [{"ticker": s, "rs_rating": rs[s], "price_above_sma200d": True} for s in members]
        if i >= 1:
            others[d] = {"N00": {"ticker": "N00", "rs_rating": 65, "price_above_sma200d": True}}
    _, _, log = run(doc, sessions, bars, rows, others=others)
    # The 10 highest-rated names, 9.5% each: 0.095 x $100,000 / $20 = 475 shares.
    assert log[0]["orders"] == {s: 475 for s in names[:10]}
    # N00 drops out of the query: it is sold and N10 takes the freed slot the same session.
    assert log[1]["orders"] == {"N00": -475, "N10": 475}
    assert log[2]["orders"] == {}


# ----- etf-momentum-rotation: Universe rule exclusions and going to cash -------------------


def test_etf_momentum_rotation_goes_to_cash():
    doc = example("etf-momentum-rotation")
    sessions = days(5)
    perf = {"E1": 0.20, "E2": 0.15, "E3": 0.10, "E4": 0.25, "E5": 0.05}
    above = [{"E1", "E2", "E3", "E5"}, {"E1", "E2", "E3", "E5"}, set(), set(), set()]
    bars = {d: {s: (50.0, 50.0) for s in perf} for d in sessions}
    rows = {d: [{"ticker": s, "perf_3m": perf[s], "price_above_sma200d": s in above[i]}
                for s in sorted(perf, key=lambda s: -perf[s])] for i, d in enumerate(sessions)}
    rt, _, log = run(doc, sessions, bars, rows)
    # E4 has the best momentum but is below its 200-day average, so the Universe rule
    # leaves it out; the top 3 members get 0.95 / 3 each = 633 shares at $50.
    assert log[0]["orders"] == {"E1": 633, "E2": 633, "E3": 633}
    # Every ETF falls below its average: all are sold, and E5 (still holding a live
    # insight from earlier) is not bought, because it is no longer a member.
    assert log[2]["orders"] == {"E1": -633, "E2": -633, "E3": -633}
    assert log[3]["orders"] == {}
    excluded = [t for t in rt.records[2]["universe"] if not t["included"]]
    assert {t["symbol"] for t in excluded} == set(perf)


def test_rows_left_out_by_universe_rules_are_not_in_the_universe():
    """A held symbol excluded by a Universe rule sees row.in_universe false (not only one the filter dropped)."""
    doc = example("etf-momentum-rotation")
    sessions = days(3)
    bars = {d: {"E1": (50.0, 50.0)} for d in sessions}
    rows = {d: [{"ticker": "E1", "perf_3m": 0.2, "price_above_sma200d": i == 0}] for i, d in enumerate(sessions)}
    rt, _, log = run(doc, sessions, bars, rows)
    assert log[0]["orders"] == {"E1": 633}
    assert matched(rt.records[1], "portfolio", "E1") == ["p1"]
    assert log[1]["orders"] == {"E1": -633}
