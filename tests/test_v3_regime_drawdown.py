"""Market regime state and drawdown pause in the v3 runtime (ADR 0033), without LEAN."""

import copy
import json
from datetime import date
from pathlib import Path

import pytest
from sigmarail_spec.document import RegimeBlock

from sigmarail_lab.v3.decision import Bar, DecisionContext, Position
from sigmarail_lab.v3.regime import RegimeState
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from sigmarail_lab.v3.state import StateBook

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
REF = lambda ns, f: {"type": "ref", "ns": ns, "field": f}  # noqa: E731
LIT = lambda v: {"type": "lit", "value": v}  # noqa: E731
LEGACY = {"weights": {"s_ma200_macro": 0.40, "s_breadth200": 0.35, "s_breadth50": 0.25},
          "threshold": 0.5, "confirm_on": 3, "confirm_off": 1, "missing": "block"}
ON = {"s_ma200_macro": 0.8, "s_breadth200": 0.6, "s_breadth50": 0.6}
OFF = {"s_ma200_macro": 0.2, "s_breadth200": 0.3, "s_breadth50": 0.3}


# ----- regime state -----------------------------------------------------------------------

def test_regime_switches_on_after_confirmation_and_off_after_one_day():
    state = RegimeState(RegimeBlock(**LEGACY))
    days = [state.update(r)[1] for r in (ON, ON, ON, ON, OFF, ON)]
    assert days == [False, False, True, True, False, False]


def test_regime_score_is_the_weighted_mean_with_missing_fields_as_zero():
    state = RegimeState(RegimeBlock(**LEGACY))
    assert state.score(ON) == pytest.approx(0.4 * 0.8 + 0.35 * 0.6 + 0.25 * 0.6)
    assert state.score({"s_ma200_macro": 1.0, "s_breadth200": None}) == pytest.approx(0.4)


def test_missing_market_row_blocks_or_allows():
    block = RegimeState(RegimeBlock(**LEGACY))
    for _ in range(3):
        block.update(ON)
    assert block.update(None) == (None, False) and block.state is False
    allow = RegimeState(RegimeBlock(**dict(LEGACY, missing="allow")))
    for _ in range(3):
        allow.update(ON)
    assert allow.update(None) == (None, True) and allow.state is True and allow.consecutive_on == 3


# ----- drawdown and pause -----------------------------------------------------------------

def test_peak_drawdown_pause_and_peak_reset():
    book = StateBook(cash=100.0)
    book.begin_decision(date(2025, 1, 2))
    assert (book.peak_equity, book.drawdown(), book.paused) == (100.0, 0.0, False)
    book.cash = 88.0
    book.begin_decision(date(2025, 1, 3))
    assert book.peak_equity == 100.0 and book.drawdown() == pytest.approx(0.12)
    book.pause_entries(20)
    assert book.paused and book.paused_until == date(2025, 1, 23)
    book.pause_entries(20)  # no extension while paused
    assert book.paused_until == date(2025, 1, 23)
    book.begin_decision(date(2025, 1, 23))
    assert book.paused
    book.begin_decision(date(2025, 1, 24))
    assert not book.paused and book.peak_equity == 88.0 and book.drawdown() == 0.0


# ----- runtime ----------------------------------------------------------------------------

DAYS = [date(2025, 1, d) for d in (2, 3, 6, 7, 8)]


def capture(market):
    return Capture.from_json({
        "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
        "members": {d.isoformat(): [{"ticker": "SPY"}] for d in DAYS},
        "market": {d.isoformat(): row for d, row in market.items()},
    })


def context(session, through, *, cash, qty=0, close=100.0):
    return DecisionContext(
        session=session, data_through=through, strategy=SPY_DOC, params={}, cash=cash,
        equity=cash + qty * close, bars={"SPY": Bar(through, close, close, close, close, 1e6)},
        positions={"SPY": Position("SPY", qty, close)} if qty else {}, open_orders=(), last_orders={})


def gated_doc(confirm_on=2):
    doc = copy.deepcopy(SPY_DOC)
    doc["regime"] = dict(LEGACY, confirm_on=confirm_on)
    doc["portfolio"]["rules"][0]["when"]["items"].append(REF("regime", "on"))
    return doc


def test_entries_wait_for_the_confirmed_regime():
    rt = StrategyRuntime(gated_doc(), {}, capture({d: ON for d in DAYS}), initial_cash=100_000.0)
    first = rt.decide(context(DAYS[1], DAYS[0], cash=100_000.0))
    second = rt.decide(context(DAYS[2], DAYS[1], cash=100_000.0))
    assert first == [] and rt.records[0]["regime"]["on"] is False
    assert [(i.symbol, i.quantity) for i in second] == [("SPY", 950)]


def test_a_document_reading_the_market_needs_market_rows():
    bare = Capture.from_json({"kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker"],
                              "members": {d.isoformat(): [{"ticker": "SPY"}] for d in DAYS}})
    with pytest.raises(ValueError, match="market rows"):
        StrategyRuntime(gated_doc(), {}, bare, initial_cash=100_000.0)


def paused_doc():
    doc = copy.deepcopy(SPY_DOC)
    doc["risk"] = {"rules": [{
        "id": "r1", "label": "Flatten and pause after a 10% drawdown",
        "when": {"type": "gte", "left": REF("acct", "drawdown"), "right": LIT(0.10)},
        "then": [{"type": "exit_fraction", "fraction": LIT(1)}, {"type": "pause_entries", "days": LIT(20)}],
    }]}
    return doc


def test_drawdown_flattens_and_blocks_reentry_while_paused():
    rt = StrategyRuntime(paused_doc(), {}, capture({}), initial_cash=100_000.0)
    # Held 950 shares at 100: equity 100,000 is the peak.
    assert rt.decide(context(DAYS[1], DAYS[0], cash=5_000.0, qty=950)) == []
    # The close falls to 88: equity 88,600, an 11.4% drawdown. Sell everything and pause.
    sold = rt.decide(context(DAYS[2], DAYS[1], cash=5_000.0, qty=950, close=88.0))
    assert [(i.symbol, i.quantity) for i in sold] == [("SPY", -950)]
    assert rt.book.paused_until == date(2025, 1, 26)
    # Flat the next day: the Portfolio rule would buy, but entries are paused.
    rt.book.positions.clear()
    rt.book.orders.clear()
    assert rt.decide(context(DAYS[3], DAYS[2], cash=88_600.0, close=88.0)) == []
