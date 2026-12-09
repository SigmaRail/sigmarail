"""Run numbers in the slot profiles match one pinned run of the example (ADR 0090 rule 4a).

Each citation names a number as the text writes it, the topic it is in, and where it comes
from in the committed extract of run 7bbffb95 (session, slot view, symbol, field). The test
fails when the number isn't in that topic's text, when it differs from the extract, or when
the extract was taken from a different document than the served example.

A number the text derives (a loss from two fills, an open from a fill less slippage) is
computed here from the extract's facts, so the derivation is written down once.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Callable

import pytest

from sigmarail_spec.document import document_hash
from sigmarail_spec.rules import SLOT_RULES

ROOT = Path(__file__).resolve().parents[1]
EXTRACT = ROOT / "tests" / "fixtures" / "run-7bbffb95-extract.json"
EXAMPLE = ROOT / "examples" / "v3" / "trend-template-breakout.json"
RUN = "7bbffb95"


@cache
def _extract() -> dict[str, Any]:
    return json.loads(EXTRACT.read_text())


def F(view: str, session: str, symbol: str | None, path: str) -> Any:
    """One value of the extract: the fact for (view, session, symbol) that holds ``path``.

    ``path`` is dotted; a number indexes a list, and ``[symbol=X]`` picks a list item by key.
    """
    head = path.split(".", 1)[0]
    for fact in _extract()["facts"]:
        if (fact["view"], fact["session"], fact["symbol"]) != (view, session, symbol) or head not in fact:
            continue
        value: Any = fact
        for part in path.split("."):
            if m := re.fullmatch(r"\[(\w+)=(.+)\]", part):
                value = next(v for v in value if v.get(m.group(1)) == m.group(2))
            elif isinstance(value, list):
                value = value[int(part)]
            else:
                value = value[part]
        return value
    raise KeyError(f"no {view} fact for {session} {symbol} with {path}")


def added(session: str) -> list[dict[str, Any]]:
    return [d for d in F("portfolio", session, None, "allocation.decisions") if d["status"] == "added"]


SLIP = 5 / 10_000  # the run's slippage, checked below against run_spec

#: (shown, places): the number as written and how it is rounded; None means "about", within 0.5%.
@dataclass(frozen=True)
class Cite:
    slot: str
    topic: str  # a capability or output id, or "rules_run"
    shown: str  # a phrase of the text; its first number is the cited one, or a quoted run value
    value: Callable[[], float]
    places: int | None = 2

    def number(self) -> float:
        m = re.search(r"\d(?:[\d,]*\d)?(?:\.\d+)?", self.shown)
        assert m, self.shown
        return float(m.group(0).replace(",", ""))


def _risk(session, symbol, path):
    return lambda: F("risk", session, symbol, path)


def _fill(session, symbol):
    return lambda: F("execution", session, symbol, "orders.0.fill_price")


def _qty(session, symbol):
    return lambda: abs(F("execution", session, symbol, "orders.0.fill_quantity"))


def _target(symbol):
    return lambda: F("portfolio", "2025-06-03", symbol, "traces.0.rules.0.effects.0.quantity")


def _bar(session, field, symbol="RBRK"):
    """A daily bar the text cites as a "what if"; the run record doesn't hold it."""
    return lambda: F("bars", session, symbol, field)


def _doc(*path):
    """A value of the example document itself, such as a parameter or a rule's priority."""
    def get():
        value: Any = json.loads(EXAMPLE.read_text())
        for part in path:
            value = next(r for r in value if r["id"] == part) if isinstance(value, list) else value[part]
        return value
    return get


def _count(session, name):
    return lambda: F("overview", session, None, f"counts.{name}")


RBRK_ENTRY = _fill("2025-06-03", "RBRK")
RBRK_STOP = _risk("2025-06-04", "RBRK", "traces.0.rules.0.effects.0.price")
RGC_ENTRY = _risk("2025-06-16", "RGC", "positions.RGC.average_price")
RISK_PER_TRADE = lambda: 0.01 * F("overview", "2025-06-03", None, "decision.equity")  # noqa: E731

CITATIONS: tuple[Cite, ...] = (
    # Universe
    Cite("universe", "sort_keep_top", "50 stocks, the limit", _count("2025-06-03", "universe_rows"), 0),
    Cite("universe", "keep_and_drop", "all 50 were on the watchlist", _count("2025-06-03", "universe_members"), 0),
    Cite("universe", "leaving_sells_nothing", "returned 50 stocks", _count("2025-06-04", "universe_rows"), 0),
    Cite("universe", "leaving_sells_nothing", "looked at 51", _count("2025-06-04", "alpha_traced"), 0),
    # Alpha
    Cite("alpha", "setup_is_the_rule", "matched 21 of", _count("2025-06-03", "alpha_matched"), 0),
    Cite("alpha", "setup_is_the_rule", "50 stocks the screen returned", _count("2025-06-03", "universe_rows"), 0),
    Cite("alpha", "flag_buys_nothing", "all 21 flagged", _count("2025-06-03", "portfolio_traced"), 0),
    Cite("alpha", "flag_buys_nothing", "bought 6", _count("2025-06-03", "orders_submitted"), 0),
    Cite("alpha", "flag_life", "gives 5",
         lambda: F("alpha", "2025-06-04", "AEVA", "traces.0.rules.0.effects.0.period_days"), 0),
    Cite("alpha", "still_a_candidate", "looked at 31 stocks", _count("2025-06-04", "portfolio_traced"), 0),
    Cite("alpha", "still_a_candidate", "26 newly flagged", _count("2025-06-04", "alpha_matched"), 0),
    Cite("alpha", "still_a_candidate", "4 flagged on 3 June", lambda: sum(
        F("portfolio", "2025-06-04", s, "allocation_decision.status") == "skipped"
        and any(d["symbol"] == s for d in F("portfolio", "2025-06-03", None, "allocation.decisions"))
        for s in ("AU", "JNUG", "PEW", "SSRM")), 0),
    Cite("alpha", "still_a_candidate", "1 holding", lambda: int(
        F("portfolio", "2025-06-04", "RGC", "allocation_decision.status") == "kept"), 0),
    Cite("alpha", "holdings_through_alpha", "looked at 51 stocks", _count("2025-06-04", "alpha_traced"), 0),
    Cite("alpha", "holdings_through_alpha", "the 50 on the watchlist", _count("2025-06-04", "universe_members"), 0),
    Cite("alpha", "confidence_and_weight", "0.998 on 4 June",
         lambda: F("alpha", "2025-06-04", "AEVA", "traces.0.rules.0.effects.0.confidence"), 3),
    # Portfolio
    Cite("portfolio", "size_from_risk", "$100,000 = $1,000",
         lambda: F("overview", "2025-06-03", None, "decision.equity"), 0),
    Cite("portfolio", "size_from_risk", "$1,000.", RISK_PER_TRADE, 0),
    Cite("portfolio", "size_from_risk", "about $4.92,", lambda: RISK_PER_TRADE() / _target("RBLX")(), 2),
    Cite("portfolio", "size_from_risk", "$85.63 against", _risk("2025-06-04", "RBLX", "traces.0.rules.0.effects.0.price"), 2),
    Cite("portfolio", "size_from_risk", "$90.25 fill", _fill("2025-06-03", "RBLX"), 2),
    Cite("portfolio", "size_from_risk", "$4.62.", lambda: _fill("2025-06-03", "RBLX")() - F(
        "risk", "2025-06-04", "RBLX", "traces.0.rules.0.effects.0.price"), 2),
    Cite("portfolio", "size_from_risk", "203.41 shares", _target("RBLX"), 2),
    Cite("portfolio", "size_from_risk", "hold 203.", _qty("2025-06-03", "RBLX"), 0),
    Cite("portfolio", "size_from_risk", "3.55 RGC shares", _target("RGC"), 2),
    Cite("portfolio", "size_from_risk", "$428.36 against", _risk("2025-06-04", "RGC", "stops.0.stop"), 2),
    Cite("portfolio", "size_from_risk", "$748.36 fill", _fill("2025-06-03", "RGC"), 2),
    Cite("portfolio", "size_from_risk", "$320,", lambda: _fill("2025-06-03", "RGC")() - F(
        "risk", "2025-06-04", "RGC", "stops.0.stop"), 0),
    Cite("portfolio", "size_from_risk", "about $960", lambda: _qty("2025-06-03", "RGC")() * (
        _fill("2025-06-03", "RGC")() - F("risk", "2025-06-04", "RGC", "stops.0.stop")), None),
    Cite("portfolio", "size_from_risk", "0.183 of equity",
         lambda: F("execution", "2025-06-03", "RBLX", "intents.0.reason.target_weight"), 3),
    Cite("portfolio", "size_from_risk", "0.027.",
         lambda: F("execution", "2025-06-03", "RGC", "intents.0.reason.target_weight"), 3),
    Cite("portfolio", "buy_once", '"held; no rule changed it"',
         lambda: F("portfolio", "2025-06-12", "RBLX", "allocation_decision.reason")),
    Cite("portfolio", "allocation_order", "matched 21 stocks", _count("2025-06-03", "portfolio_traced"), 0),
    Cite("portfolio", "allocation_order", "RBLX, HOOD, RBRK, NAGE, GRPN and RGC",
         lambda: frozenset(d["symbol"] for d in added("2025-06-03"))),
    Cite("portfolio", "allocation_order", "other 15 were skipped",
         lambda: sum(d["status"] == "skipped" for d in F("portfolio", "2025-06-03", None, "allocation.decisions")), 0),
    Cite("portfolio", "allocation_order", "6 reached",
         lambda: F("portfolio", "2025-06-03", None, "allocation.limits.max_positions"), 0),
    Cite("portfolio", "allocation_room", "RBLX at 0.183",
         lambda: F("portfolio", "2025-06-03", None, "allocation.decisions.[symbol=RBLX].weight"), 3),
    Cite("portfolio", "allocation_room", "under 0.25",
         lambda: F("portfolio", "2025-06-03", None, "allocation.limits.max_weight"), 2),
    Cite("portfolio", "allocation_room", "about 0.68", lambda: sum(d["weight"] for d in added("2025-06-03")), 2),
    Cite("portfolio", "allocation_room", "room of 1.0",
         lambda: F("portfolio", "2025-06-03", None, "allocation.limits.room"), 1),
    Cite("portfolio", "allocation_freed_slot", "10-session",
         _risk("2025-06-11", "RBRK", "traces.0.rules.0.effects.1.sessions"), 0),
    Cite("portfolio", "allocation_freed_slot", "286.82 shares",
         lambda: F("portfolio", "2025-06-12", "AEVA", "traces.0.rules.0.effects.0.quantity"), 2),
    Cite("portfolio", "allocation_freed_slot", "0.066 of equity",
         lambda: F("portfolio", "2025-06-12", "AEVA", "allocation_decision.weight"), 3),
    # Risk
    Cite("risk", "set_stop", "$99.85", RBRK_ENTRY, 2),
    Cite("risk", "set_stop", "$92.82,", RBRK_STOP, 2),
    Cite("risk", "set_stop", "$7.03", lambda: RBRK_ENTRY() - RBRK_STOP(), 2),
    Cite("risk", "sell_on_stop", "$87.55 on 10 June", _risk("2025-06-10", "RBRK", "positions.RBRK.close"), 2),
    Cite("risk", "sell_on_stop", "$92.82 stop", _risk("2025-06-10", "RBRK", "stops.0.stop"), 2),
    Cite("risk", "sell_on_stop", "all 134 shares", _qty("2025-06-11", "RBRK"), 0),
    Cite("risk", "sell_on_stop", "$87.51:", _fill("2025-06-11", "RBRK"), 2),
    Cite("risk", "sell_on_stop", "$1,654.05",
         lambda: (RBRK_ENTRY() - _fill("2025-06-11", "RBRK")()) * _qty("2025-06-11", "RBRK")(), 2),
    Cite("risk", "stop_is_checked", "$17.40 on 27 June", _risk("2025-06-27", "RGC", "positions.RGC.close"), 2),
    Cite("risk", "stop_is_checked", "$19.69 stop", _risk("2025-06-27", "RGC", "stops.0.stop"), 2),
    Cite("risk", "stop_is_checked", "76 shares left", _qty("2025-06-30", "RGC"), 0),
    Cite("risk", "stop_is_checked", "$16.66", _fill("2025-06-30", "RGC"), 2),
    Cite("risk", "stop_is_checked", "$230.44",
         lambda: (RGC_ENTRY() - _fill("2025-06-30", "RGC")()) * _qty("2025-06-30", "RGC")(), 2),
    Cite("risk", "sell_part", "held 113 shares", _risk("2025-06-16", "RGC", "positions.RGC.quantity"), 0),
    Cite("risk", "sell_part", "0.33, about",
         _risk("2025-06-17", "RGC", "traces.0.rules.1.effects.0.fraction"), 2),
    Cite("risk", "sell_part", "= 37 of them", _qty("2025-06-17", "RGC"), 0),
    Cite("risk", "sell_part", "$74.59", _fill("2025-06-17", "RGC"), 2),
    Cite("risk", "sell_part", "$2,031.26",
         lambda: (_fill("2025-06-17", "RGC")() - RGC_ENTRY()) * _qty("2025-06-17", "RGC")(), 2),
    Cite("risk", "sell_part", "203 held", _risk("2025-06-04", "RBLX", "positions.RBLX.quantity"), 0),
    Cite("risk", "sell_part", "66 sold", _qty("2025-06-25", "RBLX"), 0),
    Cite("risk", "sell_part", "94 sold", _qty("2025-06-27", "AEVA"), 0),
    Cite("risk", "move_the_stop", "entry $19.69", RGC_ENTRY, 2),
    Cite("risk", "move_the_stop", "first stop $11.27", _risk("2025-06-16", "RGC", "stops.0.stop"), 2),
    Cite("risk", "move_the_stop", "close $60.00", _risk("2025-06-16", "RGC", "positions.RGC.close"), 2),
    Cite("risk", "move_the_stop", "4.8R", lambda: F("risk", "2025-06-17", "RGC", "traces.0.rules.0.read")["pos.r"], 1),
    Cite("risk", "two_rules_one_decision", "to $19.69",
         _risk("2025-06-17", "RGC", "traces.0.rules.0.effects.0.price"), 2),
    Cite("risk", "two_rules_one_decision", "sold 37 shares", _qty("2025-06-17", "RGC"), 0),
    Cite("risk", "two_rules_one_decision", "286 shares", _qty("2025-06-12", "AEVA"), 0),
    Cite("risk", "two_rules_one_decision", "at $22.95.", _fill("2025-06-12", "AEVA"), 2),
    Cite("risk", "two_rules_one_decision", "$22.95 at 2R",
         _risk("2025-06-25", "AEVA", "traces.0.rules.0.effects.0.price"), 2),
    Cite("risk", "two_rules_one_decision", "2R.", lambda: math.floor(F(
        "risk", "2025-06-25", "AEVA", "traces.0.rules.0.read")["pos.r"]), 0),
    Cite("risk", "two_rules_one_decision", "= 94 shares", _qty("2025-06-27", "AEVA"), 0),
    Cite("risk", "two_rules_one_decision", "$34.00", _fill("2025-06-27", "AEVA"), 2),
    Cite("risk", "two_rules_one_decision", "3R.", lambda: math.floor(F(
        "risk", "2025-06-27", "AEVA", "traces.0.rules.0.read")["pos.r"]), 0),
    Cite("risk", "once_per_position", '"once per position: already fired"',
         _risk("2025-06-18", "RGC", "traces.0.rules.0.skipped")),
    Cite("risk", "cooldown", "10-session", _risk("2025-06-11", "RBRK", "traces.0.rules.0.effects.1.sessions"), 0),
    Cite("risk", "two_drawdowns", "$112,350.17", lambda: F("overview", "2025-06-18", None, "account.equity"), 2),
    Cite("risk", "two_drawdowns", "0.029", lambda: F("overview", "2025-06-23", None, "decision.drawdown"), 3),
    Cite("risk", "two_drawdowns", "$109,102.89", lambda: F("overview", "2025-06-20", None, "account.equity"), 2),
    Cite("risk", "two_drawdowns", "0.030", lambda: F("overview", "2025-06-24", None, "decision.drawdown"), 3),
    Cite("risk", "two_drawdowns", "$108,940.67", lambda: F("overview", "2025-06-23", None, "account.equity"), 2),
    Cite("risk", "two_drawdowns", "3.0%", lambda: 100 * F("overview", "run", None, "result_summary.max_drawdown"), 1),
    # Execution
    Cite("execution", "market_on_open", "bought 203 RBLX", _qty("2025-06-03", "RBLX"), 0),
    Cite("execution", "market_on_open", "$90.25", _fill("2025-06-03", "RBLX"), 2),
    Cite("execution", "market_on_open", "$90.20 open", lambda: _fill("2025-06-03", "RBLX")() / (1 + SLIP), 2),
    Cite("execution", "market_on_open", "sold 134 RBRK", _qty("2025-06-11", "RBRK"), 0),
    Cite("execution", "market_on_open", "$87.51 when", _fill("2025-06-11", "RBRK"), 2),
    Cite("execution", "whole_shares", "203.41 RBLX", _target("RBLX"), 2),
    Cite("execution", "whole_shares", "placed 203", _qty("2025-06-03", "RBLX"), 0),
    Cite("execution", "costs_from_the_run", "max($1",
         lambda: F("overview", "run", None, "run_spec.costs.commission_minimum"), 0),
    Cite("execution", "costs_from_the_run", "$0.005 ×",
         lambda: F("overview", "run", None, "run_spec.costs.commission_per_share"), 3),
    Cite("execution", "costs_from_the_run", "5 basis points",
         lambda: F("overview", "run", None, "run_spec.costs.slippage_bps"), 0),
    Cite("execution", "costs_from_the_run", "(0.05%)", lambda: F("overview", "run", None, "run_spec.costs.slippage_bps") / 100, 2),
    Cite("execution", "costs_from_the_run", "134-share sale", _qty("2025-06-11", "RBRK"), 0),
    Cite("execution", "costs_from_the_run", "$1 minimum", lambda: F("execution", "2025-06-11", "RBRK", "orders.0.fees"), 0),
    Cite("execution", "costs_from_the_run", "912-share", _qty("2025-06-03", "NAGE"), 0),
    Cite("execution", "costs_from_the_run", "$4.56", lambda: F("execution", "2025-06-03", "NAGE", "orders.0.fees"), 2),
    Cite("execution", "costs_from_the_run", "$90.2451", _fill("2025-06-03", "RBLX"), 4),
    Cite("execution", "costs_from_the_run", "open of $90.20", lambda: _fill("2025-06-03", "RBLX")() / (1 + SLIP), 2),
    Cite("execution", "costs_from_the_run", "$87.5062", _fill("2025-06-11", "RBRK"), 4),
    Cite("execution", "costs_from_the_run", "open of $87.55", lambda: _fill("2025-06-11", "RBRK")() / (1 - SLIP), 2),
    Cite("execution", "no_order_placed", "no completed 2025-05-30 bar",
         lambda: F("overview", "2025-06-02", None, "skipped").split(" for any symbol")[0]),
    Cite("execution", "limit_for_the_day", "open $99.80", lambda: RBRK_ENTRY() / (1 + SLIP), 2),
    Cite("execution", "limit_for_the_day", "open $99.80", _bar("2025-06-03", "open"), 2),
    Cite("execution", "limit_for_the_day", "low $97.94", _bar("2025-06-03", "low"), 2),
    Cite("execution", "buy_stops", "open $102.80", _bar("2025-06-06", "open"), 2),
    Cite("execution", "buy_stops", "$102.85 with slippage", lambda: _bar("2025-06-06", "open")() * (1 + SLIP), 2),
    Cite("execution", "attached_stop", "first stop of $92.82", RBRK_STOP, 2),
    Cite("execution", "attached_stop", "$92.77", lambda: RBRK_STOP() * (1 - SLIP), 2),
    Cite("execution", "attached_stop", "$92.37", _bar("2025-06-09", "low"), 2),
    Cite("execution", "attached_stop", "$87.51", _fill("2025-06-11", "RBRK"), 2),
    Cite("execution", "attached_stop", "$87.506 with costs", _fill("2025-06-11", "RBRK"), 3),
    Cite("execution", "attached_stop", "92.820 less", RBRK_STOP, 3),
    Cite("execution", "attached_stop", "= 92.7736", lambda: RBRK_STOP() * (1 - SLIP), 4),
    Cite("execution", "attached_stop", "against 87.5062", _fill("2025-06-11", "RBRK"), 4),
    Cite("execution", "attached_stop", "$5.27", lambda: RBRK_STOP() * (1 - SLIP) - _fill("2025-06-11", "RBRK")(), 2),
    Cite("execution", "attached_stop", "about $706",
         lambda: (RBRK_STOP() * (1 - SLIP) - _fill("2025-06-11", "RBRK")()) * _qty("2025-06-11", "RBRK")(), None),
    Cite("execution", "attached_stop", "134 shares", _qty("2025-06-11", "RBRK"), 0),
    # Values of the example document the text names beside the run's numbers
    Cite("portfolio", "size_from_risk", "1% of", lambda: 100 * _doc("params", "risk_pct", "value")(), 0),
    Cite("portfolio", "size_from_risk", "2 ÷ 100: for", _doc("params", "stop_atr", "value"), 0),
    Cite("portfolio", "size_from_risk", "hold 3.", _qty("2025-06-03", "RGC"), 0),
    Cite("portfolio", "allocation_order", "6 × 1%",
         lambda: F("portfolio", "2025-06-03", None, "allocation.limits.max_positions"), 0),
    Cite("portfolio", "allocation_order", "1% = 6%", lambda: 100 * _doc("params", "risk_pct", "value")(), 0),
    Cite("portfolio", "allocation_order", "6%.", lambda: F("portfolio", "2025-06-03", None, "allocation.limits.max_positions")
         * 100 * _doc("params", "risk_pct", "value")(), 0),
    Cite("risk", "two_rules_one_decision", "priority 20", _doc("risk", "rules", "r2", "priority"), 0),
    Cite("risk", "two_rules_one_decision", "priority 10", _doc("risk", "rules", "r3", "priority"), 0),
    Cite("risk", "rules_run", "priority 40", _doc("risk", "rules", "r0", "priority"), 0),
    Cite("risk", "sell_part", "0.33)", _risk("2025-06-17", "RGC", "traces.0.rules.1.effects.0.fraction"), 2),
    Cite("risk", "two_rules_one_decision", "0.33)", _risk("2025-06-27", "AEVA", "traces.0.rules.0.effects.0.fraction"), 2),
    Cite("execution", "limit_for_the_day", "$99.00", lambda: min(_bar("2025-06-03", "open")(), 99.0)
         if _bar("2025-06-03", "low")() <= 99.0 else float("nan"), 2),
    Cite("execution", "attached_stop", "5 bps =", lambda: F("overview", "run", None, "run_spec.costs.slippage_bps"), 0),
)


def _topic_text(slot: str, topic: str) -> str:
    profile = SLOT_RULES[slot].profile
    if topic == "rules_run":
        return profile.rules_run
    return next(i.text for i in (*profile.capabilities, *profile.outputs) if i.id == topic)


def test_the_extract_is_of_the_served_example():
    extract = _extract()
    assert extract["run_id"].startswith(RUN)
    served = document_hash(json.loads(EXAMPLE.read_text()))
    assert served.removeprefix("sha256:") == extract["document_hash"].removeprefix("sha256:"), (
        "the example changed since the pinned run: take a new extract and update the numbers")


def test_the_run_costs_are_the_ones_derivations_use():
    assert F("overview", "run", None, "run_spec.costs.slippage_bps") / 10_000 == SLIP


@pytest.mark.parametrize("cite", CITATIONS, ids=lambda c: f"{c.slot}.{c.topic}:{c.shown}")
def test_cited_number_matches_the_run(cite: Cite):
    text = _topic_text(cite.slot, cite.topic)
    assert cite.shown in text, f"{cite.slot}.{cite.topic} no longer says {cite.shown!r}"
    actual = cite.value()
    if isinstance(actual, frozenset):
        assert set(re.findall(r"\b[A-Z]{2,}\b", cite.shown)) == actual, f"{cite.shown!r}: the run gives {actual}"
    elif isinstance(actual, str):
        assert actual in cite.shown, f"{cite.shown!r}: the run says {actual!r}"
    elif cite.places is None:
        assert math.isclose(cite.number(), actual, rel_tol=0.005), f"{cite.shown!r}: the run gives {actual}"
    else:
        # Half up, as a person rounds: 92.365 is written 92.37.
        assert abs(cite.number() - actual) <= 0.5 * 10 ** -cite.places + 1e-9, f"{cite.shown!r}: the run gives {actual}"


def test_every_topic_that_cites_the_run_has_a_citation():
    cited = {(c.slot, c.topic) for c in CITATIONS}
    for slot, rules in SLOT_RULES.items():
        for item in (*rules.profile.capabilities, *rules.profile.outputs):
            if item.run:
                assert item.run == RUN, f"{slot}.{item.id}: run {item.run} has no extract"
                assert (slot, item.id) in cited, f"{slot}.{item.id} cites the run but no number is checked"


def test_the_attached_stop_what_if_is_first_hit_on_9_june():
    """Execution's contrast: an attached stop at RBRK's first stop would have sold on 9 June, not before."""
    stop = RBRK_STOP()
    lows = {s: F("bars", s, "RBRK", "low") for s in ("2025-06-03", "2025-06-04", "2025-06-05", "2025-06-06", "2025-06-09")}
    assert [s for s, low in lows.items() if low <= stop] == ["2025-06-09"]
    assert F("bars", "2025-06-09", "RBRK", "open") > stop  # so it fills at the stop, not at a gap open


def test_aeva_matched_at_seven_decisions_in_a_row():
    """Alpha's "How long a flag lasts": a1 matched AEVA at seven decisions, 4 to 12 June, and not on 3 June."""
    assert "seven decisions in a row, 4 to 12 June" in _topic_text("alpha", "flag_life")
    sessions = sorted(f["session"] for f in _extract()["facts"] if f["view"] == "alpha" and f["symbol"] == "AEVA"
                      and f["traces"][0]["rules"][0]["status"] == "matched")
    assert sessions == ["2025-06-04", "2025-06-05", "2025-06-06", "2025-06-09", "2025-06-10", "2025-06-11",
                        "2025-06-12"]
    assert "AEVA" not in {d["symbol"] for d in F("portfolio", "2025-06-03", None, "allocation.decisions")}


# --- Every number in a run-citing topic is accounted for ---------------------------------------

#: Numbers in run-citing topics that aren't the run's: values the author chose for an
#: illustration or a recipe, and arithmetic shown in words. Each says why it isn't checked.
ALLOWED: dict[tuple[str, str], dict[str, str]] = {
    ("alpha", "setup_is_the_rule"): {"90": "the screen field's window, a definition"},
    ("alpha", "flag_life"): {"2.5": "rounding rule, illustrated", "2": "rounding rule, illustrated",
                             "1": "the minimum and an illustrated choice", "3": "an illustrated choice",
                             "90": "the screen field's window"},
    ("alpha", "still_a_candidate"): {"50": "a field's window"},
    ("alpha", "holdings_through_alpha"): {"90": "the screen field's window"},
    ("alpha", "confidence_and_weight"): {"100": "the rule's formula"},
    ("portfolio", "size_from_risk"): {"100": "the rule's formula", "1.0": "a recipe's grade", "95": "a recipe's threshold",
                                      "90": "a recipe's threshold", "0.5": "a recipe's grade",
                                      "0.03": "a recipe's floor", "4.2": "arithmetic of the recipe, not the run"},
    ("portfolio", "buy_once"): {"2.5": "a recipe's range", "5": "a recipe's range"},
    ("portfolio", "allocation_order"): {"0.25": "arithmetic of a half-size pilot", "4": "the methods' range"},
    ("portfolio", "allocation_room"): {"1": "the formula"},
    ("risk", "set_stop"): {"100": "the rule's formula"},
    ("risk", "sell_part"): {"1.5": "a proof case's add, not this run", "20": "a recipe's threshold", "1": "the formula"},
    ("risk", "two_drawdowns"): {"0.1": "how to read the value", "10": "how to read the value"},
    ("execution", "limit_for_the_day"): {"99": "the what-if's chosen limit", "21": "a recipe's average"},
    # A dated illustration from the live funnel, not the run: the counts move every session, so
    # the text names the session they are true for (DATED below) and each number is listed here.
    ("universe", "funnel"): {"200": "an example field's window", "20": "the condition field's window",
                             "4": "the illustration's date",
                             "2026": "the illustration's date", "442": "the dated session's matched count",
                             "50": "the worked example's Keep the top limit",
                             "10,000,000": "the condition's threshold, as written",
                             "144": "the dated session's removes-alone count", "10": "the threshold in words"},
    ("execution", "buy_stops"): {"1.03": "a recipe's cap", "102": "the what-if's chosen stop and limit",
                                 "101": "the what-if's chosen stop"},
}

_NUMBER = re.compile(r"(?<![\w.])\d(?:[\d,]*\d)?(?:\.\d+)?(?!\w)")
_DATE = re.compile(r"(?<![\w.])(\d{1,2})(?= June| to \d{1,2} June)")


def _run_citing_topics():
    for slot, rules in SLOT_RULES.items():
        for item in (*rules.profile.capabilities, *rules.profile.outputs):
            if item.run:
                yield slot, item.id
    yield "risk", "rules_run"  # its example names a run session
    yield from DATED  # live, dated illustrations: every number is allowed with a reason


# Topics whose example quotes live counts for one session, and the date the text must name.
DATED: dict[tuple[str, str], str] = {("universe", "funnel"): "on 4 December 2026"}


def test_a_live_illustration_names_its_session():
    for (slot, topic), date in DATED.items():
        assert date in _topic_text(slot, topic), f"{slot}.{topic}: live counts must say they are for {date}"
        assert not next(i for i in SLOT_RULES[slot].profile.capabilities if i.id == topic).run, (
            f"{slot}.{topic}: live counts are not run citations")


def _sessions() -> set[str]:
    return {f["session"] for f in _extract()["facts"]}


@pytest.mark.parametrize(("slot", "topic"), list(_run_citing_topics()), ids=lambda v: v)
def test_every_number_in_a_run_citing_topic_is_checked(slot, topic):
    """A number is inside a cited phrase, repeats a cited number, is a run session's date, or is allowed."""
    text = _topic_text(slot, topic)
    cites = [c for c in CITATIONS if (c.slot, c.topic) == (slot, topic)]
    covered = [False] * len(text)
    cited_numbers = set()
    for c in cites:
        for m in re.finditer(re.escape(c.shown), text):
            covered[m.start():m.end()] = [True] * (m.end() - m.start())
        if (n := _NUMBER.search(c.shown)) is not None:
            cited_numbers.add(n.group(0))
    dates = {m.start() for m in _DATE.finditer(text)}
    code = re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), text)  # names in code aren't numbers
    allowed = ALLOWED.get((slot, topic), {})
    unchecked = []
    for m in _NUMBER.finditer(code):
        token = m.group(0)
        if all(covered[m.start():m.end()]) or token in cited_numbers or token in allowed:
            continue
        if m.start() in dates:
            assert f"2025-06-{int(token):02d}" in _sessions(), f"{slot}.{topic}: {token} June isn't a run session"
            continue
        unchecked.append(text[max(0, m.start() - 20):m.end() + 10])
    assert not unchecked, f"{slot}.{topic}: numbers not checked against the run: {unchecked}"


def test_allowed_numbers_are_still_in_the_text():
    for (slot, topic), tokens in ALLOWED.items():
        text = _topic_text(slot, topic)
        for token in tokens:
            assert re.search(rf"(?<![\w.]){re.escape(token)}(?!\w)", text), f"{slot}.{topic}: {token} is gone"
