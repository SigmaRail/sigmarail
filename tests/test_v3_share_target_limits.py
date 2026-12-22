"""A ``target_quantity`` the allocation reduced is placed at the reduced size (#722, ADR 0013)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar, DecisionContext, OrderState, Position
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
DAYS = [date(2025, 3, 3), date(2025, 3, 4), date(2025, 3, 5)]
CASH = 100_000.0


def lit(value):
    return {"type": "lit", "value": value}


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def _doc(shares, *, held_shares=None, risk=(), **limits):
    """Each candidate's share target is ``shares[ticker]``; a holding's is ``held_shares``."""
    doc = json.loads(json.dumps(SPY_DOC))
    doc["universe"]["query"]["fields"]["sector"] = ref("row", "sector")
    closed = {"type": "not", "item": ref("pos", "is_open")}
    doc["portfolio"]["rules"] = [
        {"id": f"p_{ticker.lower()}", "label": f"Buy {ticker}",
         "when": {"type": "all", "items": [closed, {"type": "eq", "left": ref("row", "ticker"), "right": lit(ticker)}]},
         "then": [{"type": "target_quantity", "quantity": lit(quantity)}]}
        for ticker, quantity in shares.items()]
    if held_shares is not None:
        doc["portfolio"]["rules"].append(
            {"id": "p_held", "label": "Add", "when": ref("pos", "is_open"),
             "then": [{"type": "target_quantity", "quantity": lit(held_shares)}]})
    if risk:
        doc["risk"] = {"rules": list(risk)}
    doc["portfolio"]["allocation"].update({
        "max_positions": lit(5), "max_weight": lit(1), "max_exposure": lit(1), "cash_buffer": lit(0),
        "overflow": "skip", **limits})
    return doc


class Desk:
    """The runtime with a broker that fills every order at the data date's close."""

    def __init__(self, doc, tickers, cash=CASH):
        members = [{"ticker": t, "sector": "Tech"} for t in tickers]
        self.doc, self.cash = doc, cash
        self.rt = StrategyRuntime(doc, {}, Capture.from_json({
            "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "sector"],
            "members": {d.isoformat(): members for d in DAYS}}), initial_cash=cash)
        self.qty, self.last, self.close, self.orders = {}, {}, {}, 0

    def decide(self, i, prices):
        """Decide session ``i`` on ``prices`` (a ticker left out has no bar) and fill; the order quantities."""
        self.close.update(prices)
        session, through = DAYS[i], DAYS[i - 1]
        intents = self.rt.decide(DecisionContext(
            session=session, data_through=through, strategy=self.doc, params={}, cash=self.cash,
            equity=self.cash + sum(q * self.close[s] for s, q in self.qty.items()),
            bars={s: Bar(through, p, p, p, p, 1e6) for s, p in prices.items()},
            positions={s: Position(s, q, self.close[s]) for s, q in self.qty.items()},
            open_orders=(), last_orders=dict(self.last)))
        for intent in intents:
            if intent.symbol not in self.close:
                continue
            self.orders += 1
            self.cash -= intent.quantity * self.close[intent.symbol]
            self.qty[intent.symbol] = self.qty.get(intent.symbol, 0) + intent.quantity
            self.last[intent.symbol] = OrderState(self.orders, intent.symbol, intent.quantity, "moo", "filled", session)
        return {intent.symbol: intent.quantity for intent in intents}

    def decisions(self, symbol):
        """The last session's allocation decisions for ``symbol``: status and the two share counts."""
        return [(d["status"], d.get("requested_quantity"), d.get("quantity"))
                for d in self.rt.records[-1]["allocation"]["decisions"] if d["symbol"] == symbol]


def test_a_share_target_above_max_weight_buys_the_cap_through_a_full_step():
    desk = Desk(_doc({"AAA": 500}, max_weight=lit(0.25)), ["AAA"])
    # 25% of $100,000 at $101 is 247.52 shares.
    assert desk.decide(1, {"AAA": 101.0}) == {"AAA": 247}
    record = desk.rt.records[-1]
    assert record["allocation"]["decisions"] == [
        {"symbol": "AAA", "status": "capped_max_weight", "weight": 0.25, "reason": "capped to max_weight 0.25",
         "requested_quantity": 500, "quantity": 247}]
    assert record["orders"][0]["reason"] == {**record["orders"][0]["reason"], "target_weight": None,
                                             "target_quantity": 247}
    # The next session holds 247 shares and trades nothing.
    assert desk.decide(2, {"AAA": 101.0}) == {}
    assert desk.rt.book.positions["AAA"].quantity == 247


def test_a_cap_worth_less_than_one_share_places_no_order():
    # 0.1% of $100,000 is $100; one share costs $101.
    desk = Desk(_doc({"AAA": 5}, max_weight=lit(0.001)), ["AAA"])
    assert desk.decide(1, {"AAA": 101.0}) == {}
    assert desk.decisions("AAA") == [("capped_max_weight", 5, 0)]


def test_overflow_scale_shrinks_share_targets():
    # 60% and 40% wanted, 50% room: the factor is 0.5, so 300 and 200 shares at $100.
    desk = Desk(_doc({"AAA": 600, "BBB": 400}, max_exposure=lit(0.5), overflow="scale"), ["AAA", "BBB"])
    assert desk.decide(1, {"AAA": 100.0, "BBB": 100.0}) == {"AAA": 300, "BBB": 200}
    assert desk.decisions("AAA") == [("scaled", 600, 300)]
    assert desk.decisions("BBB") == [("scaled", 400, 200)]


def test_a_target_capped_then_scaled_records_the_shares_on_the_final_decision():
    # 80% is capped to 60%; with the other 40% it's scaled by 0.5 to 30%.
    desk = Desk(_doc({"AAA": 800, "BBB": 400}, max_weight=lit(0.6), max_exposure=lit(0.5), overflow="scale"),
                ["AAA", "BBB"])
    assert desk.decide(1, {"AAA": 100.0, "BBB": 100.0}) == {"AAA": 300, "BBB": 200}
    assert desk.decisions("AAA") == [("capped_max_weight", None, None), ("scaled", 800, 300)]


def test_a_group_limit_clips_a_share_target():
    group = {"by": "sector", "max_positions": lit(5), "max_weight": lit(0.5), "overflow": "clip"}
    desk = Desk(_doc({"AAA": 300, "BBB": 300}, groups=[group]), ["AAA", "BBB"])
    # AAA takes 30%; the sector has 20% left for BBB.
    assert desk.decide(1, {"AAA": 100.0, "BBB": 100.0}) == {"AAA": 300, "BBB": 200}
    assert desk.decisions("AAA") == [("added", None, None)]
    assert desk.decisions("BBB") == [("clipped", 300, 200)]


@pytest.mark.parametrize(("cash", "price", "shares"), [
    (100_000.0, 101.0, 247),   # below the cap
    (100_000.0, 100.0, 250),   # exactly at it
    (99_999.99, 33.37, 749),   # just below it, with a weight that isn't exact in binary
])
def test_an_unreduced_share_target_is_placed_as_written(cash, price, shares):
    desk = Desk(_doc({"AAA": shares}, max_weight=lit(0.25)), ["AAA"], cash=cash)
    assert desk.decide(1, {"AAA": price}) == {"AAA": shares}
    assert desk.decisions("AAA") == [("added", None, None)]


def test_no_unreduced_share_target_loses_a_share_to_rounding():
    # The weight of n shares converts back to n - 1 for some n and prices; untouched targets skip that.
    for price in (0.07, 3.3, 17.93, 101.01, 333.33):
        for shares in range(1, 60):
            desk = Desk(_doc({"AAA": shares}), ["AAA"], cash=99_999.97)
            assert desk.decide(1, {"AAA": price}) == {"AAA": shares}, (price, shares)


def test_a_reduction_to_an_exact_share_count_keeps_that_share():
    # 29% of $100,000 is 290 shares at $100; in binary, 0.29 × 100,000 ÷ 100 is just below 290.
    desk = Desk(_doc({"AAA": 500}, max_weight=lit(0.29)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 290}


def test_a_share_target_with_no_price_stays_as_written_beside_scaled_ones():
    desk = Desk(_doc({"AAA": 1000, "NEW": 10}, max_exposure=lit(0.5), overflow="scale"), ["AAA", "NEW"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 500, "NEW": 10}
    assert desk.decisions("NEW") == [("added", None, None)]


def test_an_add_to_a_holding_stops_at_max_weight():
    desk = Desk(_doc({"AAA": 200}, held_shares=400, max_weight=lit(0.25)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 200}
    assert desk.decide(2, {"AAA": 100.0}) == {"AAA": 50}
    assert desk.decisions("AAA") == [("increased", 400, 250)]


def test_an_add_to_a_holding_stops_at_the_room_left():
    desk = Desk(_doc({"AAA": 200}, held_shares=400, max_exposure=lit(0.3)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 200}
    assert desk.decide(2, {"AAA": 100.0}) == {"AAA": 100}
    assert desk.decisions("AAA") == [("capped_room", 400, 300)]


def test_a_holding_already_at_the_cap_is_neither_raised_nor_cut():
    desk = Desk(_doc({"AAA": 250}, held_shares=400, max_weight=lit(0.25)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 250}
    assert desk.decide(2, {"AAA": 100.0}) == {}
    assert desk.decisions("AAA") == [("capped_max_weight", 400, 250)]


def test_a_lower_share_target_for_a_holding_above_the_cap_is_placed_as_written():
    # 250 shares rise to $200: 40% of equity. 220 shares is still above the 25% cap (ADR 0045 rule 3).
    desk = Desk(_doc({"AAA": 250}, held_shares=220, max_weight=lit(0.25)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 250}
    assert desk.decide(2, {"AAA": 200.0}) == {"AAA": -30}
    assert desk.decisions("AAA") == [("retargeted", None, None)]


HALF = {"id": "r_half", "label": "Sell half", "when": lit(True),
        "then": [{"type": "exit_fraction", "fraction": lit(0.5)}]}


def test_a_risk_exit_sells_a_fraction_of_the_reduced_share_target():
    # Held 200, target 400 reduced to 250: half of 250 is held, so 75 are sold.
    desk = Desk(_doc({"AAA": 200}, held_shares=400, risk=[HALF], max_weight=lit(0.25)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 200}
    assert desk.decide(2, {"AAA": 100.0}) == {"AAA": -75}


def test_a_risk_exit_on_a_holding_at_the_cap_sells_from_the_position():
    # Half of the refused 600-share target would be 300: a Risk exit that buys 50.
    desk = Desk(_doc({"AAA": 250}, held_shares=600, risk=[HALF], max_weight=lit(0.25)), ["AAA"])
    assert desk.decide(1, {"AAA": 100.0}) == {"AAA": 250}
    assert desk.decide(2, {"AAA": 100.0}) == {"AAA": -125}
