"""One decision session's timeline, per ``schedule.decide`` and stage (ADR 0101).

``decision_timeline(decide)`` returns the steps of one decision session D in order: the data the
decision reads and when it is cut, the decision with its slots, when orders are sent, when each
order type fills, and where stops are checked. Each step has a ``backtest``, a ``paper`` and a
``live`` entry.

It only restates accepted records (rule 2): every entry cites the records its time, price basis
or rule comes from, as ``{"record": "0098", "rule": "2"}``. It adds no timing of its own, so a
change to a cited record changes this module in the same pull request.

``definitions`` says what D, D−1 and D+1 mean. ``differences`` lists, per decide value, every way a paper entry differs from the backtest's,
each with its kind and its records (rule 3). It is complete for the records 0101 cites, and the
backtest-vs-paper parity test (#927) accepts a difference only if it is listed here. A paper
entry names the differences that apply to it by id.

``paper`` says whether paper runs the decide value today (0096 rule 7, 0098 rule 8). ``live`` is
"not available yet" with no times or fills: no record covers real-money trading
(rule 5).
"""

from __future__ import annotations

import copy
import json
from typing import Any

from .document import DECIDE_VALUES, RUNTIME_DECISION_MINUTES, RUNTIME_ORDERS

VERSION = 1

#: The slots in the order a decision runs them (ADR 0101 rule 1).
SLOT_ORDER = ("Universe", "Alpha", "Portfolio", "Risk", "Execution")

#: The kinds of difference ADR 0101 rule 3 lists, in its order.
DIFFERENCE_KINDS = ("inputs", "skipped_sessions", "sales_and_stops", "fills")

#: The outcomes of a sale held for its stop change, live (ADR 0028 rule 6 as amended 2026-12-10).
SALE_OUTCOMES = ("stop_filled_first", "cancel_unconfirmed", "split_to_none", "stop_restored_triggered")

#: Each outcome in plain words, served beside its code: the trace records the code (#946).
OUTCOME_WORDS = {
    "stop_filled_first": "The stop sold the shares before its change was confirmed, so the sale isn't sent.",
    "cancel_unconfirmed": "The broker didn't confirm the stop change by the deadline, so the sale isn't sent.",
    "split_to_none": "A reverse split rounded the sale down to no shares, so nothing is sent.",
    "stop_restored_triggered": ("A stop put back after the market had already passed its price is refused, so the "
                                "position is sold at market."),
}

#: The steps of a session, in order (ADR 0101 rule 1).
STEP_IDS = ("data", "decision", "orders_sent", "fills", "stops")

LIVE = {"available": False, "text": "not available yet"}

#: What D, D−1 and D+1 mean, served as the timeline's first line (#946). Text from the Architect's
#: truth check on #946; the timings restate 0015 and 0096 rule 1, and 0098 rule 2 for "near the end".
DEFINITIONS = {
    "session": ("D is the trading day the decision is made on. D−1 is the trading day before it, and D+1 the one "
                "after."),
    "timings": {
        "before_open": "Trade at the open: the strategy decides before D opens, using prices through D−1's close.",
        "at_close": "Trade at the close: it decides near the end of D, using D's prices.",
    },
    "cites": [{"record": "0015"}, {"record": "0096", "rule": "1"}, {"record": "0098", "rule": "2"}],
}

#: Whether paper runs each decide value today. Paper at the close is refused at deploy until 0098 is
#: built (0096 rule 7, 0098 rule 8); its entries still describe what paper will do. The backend's
#: promotion gate holds the refusal, and its test ties the two together.
PAPER_AVAILABILITY: dict[str, dict[str, Any]] = {
    "before_open": {
        "available": True,
        "text": "Paper runs this timing.",
        "cites": [{"record": "0099", "rule": "7"}],
    },
    "at_close": {
        "available": False,
        "text": ("Not available yet: paper at the close is refused at deploy until live decisions at the close "
                 "(ADR 0098) are built. The paper entries say what it will do."),
        "cites": [{"record": "0096", "rule": "7"}, {"record": "0098", "rule": "8"}],
    },
}

#: The #816 measurement carried with the stand-in step under at_close (ADR 0101 rule 4).
STAND_IN_MEASUREMENT = {
    "label": "measurement",
    "source": "#816",
    "bars": "SIP",
    "period": "2024-11 to 2025",
    "median_gap_to_close_bp": 24,
    "p90_gap_to_close_bp": 76,
    "breakout_rule_disagreement_pct": 15.8,
    "text": ("Measured, not modelled: on SIP bars from 2024-11 through 2025, the price at 15:45 ET was a median "
             "24 bp from the close (p90 76 bp), and a \"close above the prior 20-day high\" rule disagreed with "
             "the close on 15.8% of the days it was true at either time. A paper run's own drift, measured "
             "against its feed, is shown beside it once the run has one."),
    "cites": [{"record": "0098", "rule": "2"}, {"record": "0098", "rule": "7"}],
}


def _cite(record: str, rule: str | None = None) -> dict[str, str]:
    return {"record": record} if rule is None else {"record": record, "rule": rule}


def _entry(text: str, cites: list[dict[str, str]], time: str | None = None,
           differences: tuple[str, ...] = ()) -> dict[str, Any]:
    entry: dict[str, Any] = {"text": text, "cites": cites}
    if time is not None:
        entry["time"] = time
    if differences:
        entry["differences"] = list(differences)
    return entry


def _step(step_id: str, title: str, backtest: dict[str, Any], paper: dict[str, Any],
          **extra: Any) -> dict[str, Any]:
    return {"id": step_id, "title": title, "backtest": backtest, "paper": paper, "live": dict(LIVE), **extra}


# -- differences (ADR 0101 rule 3) -------------------------------------------------------------

_SALE_SUMMARY = ("On paper, a sale of a position with a resting stop waits until the broker confirms the stop is "
                 "cancelled, or cut to the shares left, so the stop and the sale can't both sell the same shares. A "
                 "backtest has nothing to wait for.")

_SALES_AND_STOPS_OPEN = {
    "id": "sale_waits_for_stop_change",
    "kind": "sales_and_stops",
    "step": "stops",
    "text": ("Paper holds every sale until the broker confirms its stop change, and sends a closing sale by "
             "09:25 ET. A held sale ends one of four ways: the stop sold first; the change wasn't confirmed by the "
             "deadline; a reverse split rounded the sale to no shares; or a stop put back after the market passed "
             "its price sells at market. Every minute, paper checks the broker's orders and puts back any "
             "attached stop that is missing or the wrong size. A resting stop doesn't trigger before the open, so "
             "the stop can't sell first in the morning. A backtest has no broker confirmation to wait for."),
    "summary": _SALE_SUMMARY,
    "outcomes": list(SALE_OUTCOMES),
    "outcome_words": dict(OUTCOME_WORDS),
    "reconcile": True,
    "cites": [_cite("0028", "6"), _cite("0099", "7")],
}

_SALES_AND_STOPS_CLOSE = {
    "id": "sale_waits_for_stop_change",
    "kind": "sales_and_stops",
    "step": "stops",
    "text": ("Paper holds every sale until the broker confirms its stop change, requested at the decision, and "
             "sends it by 15:48:30 ET. A held sale ends one of four ways: the stop sold first; the change wasn't "
             "confirmed by the deadline; a reverse split rounded the sale to no shares; or a stop put back after "
             "the market passed its price sells at market. A rejected market-on-close sale has its stop placed "
             "again at once. After the close, paper checks the broker's orders and gives shares a sale didn't sell "
             "their stop again before the next open. A backtest has no broker confirmation to wait for."),
    "summary": _SALE_SUMMARY,
    "outcomes": list(SALE_OUTCOMES),
    "outcome_words": dict(OUTCOME_WORDS),
    "reconcile": True,
    "cites": [_cite("0028", "6"), _cite("0099", "7"), _cite("0098", "5")],
}

_SKIPPED_CAPTURE = {
    "id": "capture_missing",
    "kind": "skipped_sessions",
    "step": "decision",
    "summary": ("Paper skips a day whose nightly data file is late, missing or damaged, and alerts you; orders "
                "already at the broker keep working."),
    "text": ("Paper skips a session whose nightly data file is late, missing or doesn't match its hash, with an alert; "
             "resting orders and stops keep working. A backtest never skips for this reason."),
    "cites": [_cite("0099", "3")],
}

_OTHERS = {
    "id": "others_through_d",
    "kind": "inputs",
    "step": "data",
    "summary": ("A stock you hold keeps its data after it leaves the universe, so your rules can still judge it. A "
                "backtest prepares that data ahead for every stock in the universe on any day of the run. Paper "
                "prepares it only for stocks that were in the universe by D, or that it holds or has an order in. "
                "The decision reads the same rows either way."),
    "text": ("Besides the day's universe, a backtest prepares rows for every ticker that is in the universe on any "
             "date of the run, future dates included. Paper prepares them as of D for every ticker that was in the "
             "universe in any session of the deployment through D, plus every ticker it holds or has an open order "
             "in."),
    "cites": [_cite("0099", "1")],
}

DIFFERENCES: dict[str, list[dict[str, Any]]] = {
    "before_open": [
        _OTHERS,
        _SKIPPED_CAPTURE,
        _SALES_AND_STOPS_OPEN,
    ],
    "at_close": [
        {
            "id": "stand_in_prices",
            "kind": "inputs",
            "step": "data",
            "summary": ("A backtest decides on D's final close; paper has to decide at 15:47, so it decides on prices "
                        "up to 15:45. The measurement shows how far apart those usually are."),
            "text": ("The backtest decides on D's stored close as its stand-in for the 15:45 ET price. Paper reads "
                     "the deployment's live price feed (today Alpaca's IEX feed) at 15:45 ET."),
            "cites": [_cite("0098", "3")],
        },
        {
            "id": "live_source_none_refused",
            "kind": "inputs",
            "step": "data",
            "text": ("A document that reads a field with no live value at 15:45 ET, such as the VIX close or the day's own "
                     "volume, is refused at deploy, unless it reads only earlier days' values of it (lag). "
                     "A backtest reads every field."),
            "cites": [_cite("0098", "3")],
        },
        _OTHERS,
        _SKIPPED_CAPTURE,
        {
            "id": "stand_ins_late",
            "kind": "skipped_sessions",
            "step": "decision",
            "text": ("Paper skips a session whose stand-in rows aren't appended by the decision time, with an alert "
                     "naming what was late; resting orders and stops keep working. A backtest never skips for this "
                     "reason."),
            "cites": [_cite("0098", "6")],
        },
        {
            "id": "early_close_skipped",
            "kind": "skipped_sessions",
            "step": "decision",
            "text": ("Paper skips an early-close session with an alert until Alpaca's cutoff for closing-auction orders "
                     "on early-close days is "
                     "confirmed on paper; resting orders and stops keep working. A backtest never skips it."),
            "cites": [_cite("0098", "2")],
        },
        _SALES_AND_STOPS_CLOSE,
        {
            "id": "close_fills_simulated",
            "kind": "fills",
            "step": "fills",
            "summary": ("Paper's closing fills are the broker's simulation, not real closing-auction fills, so they "
                        "don't prove what a real close fill would be."),
            "text": ("Alpaca paper simulates market-on-close fills against quotes and may not fill at the official "
                     "close, so paper's close fills aren't evidence of close fills. Each fill records the official "
                     "close beside its price."),
            "cites": [_cite("0098", "7")],
        },
        {
            "id": "later_orders_after_close",
            "kind": "fills",
            "step": "orders_sent",
            "text": ("Orders for later sessions are sent after D's close: day orders after 16:00 ET, a market order "
                     "at the open after 19:00 ET, and the attached stop of an entry filled at the close once its "
                     "fill is reported. A backtest places them at the decision; both work from D+1."),
            "cites": [_cite("0098", "4")],
        },
    ],
}


# -- order fills (ADR 0101 rule 1, "when each order type fills") --------------------------------

_DAY_ORDER_TEXT = {
    ("limit", "day"): "A buy fills when the low reaches the limit, at the lower of the open and the limit; a sell "
                      "when the high reaches it, at the higher of the open and the limit.",
    ("stop", "day"): "A buy stop fills when the high reaches the stop, at the higher of the open and the stop.",
    ("stop_limit", "day"): "Doesn't fill when the open is above the limit; otherwise it fills as a stop.",
}


def _order_fills(decide: str) -> list[dict[str, Any]]:
    session = "D" if decide == "before_open" else "D+1"
    rows = []
    for order_type, when in sorted(RUNTIME_ORDERS[decide]):
        key = f"{order_type}:{when}"
        if (order_type, when) == ("market", "open"):
            if decide == "before_open":
                backtest = _entry("Fills at D's open, with the run's costs and slippage on top.",
                                  [_cite("0015"), _cite("0007")], time="D's open")
            else:
                backtest = _entry("Fills at D+1's open, with the run's costs and slippage on top.",
                                  [_cite("0096", "2"), _cite("0007")], time="D+1's open")
            paper = _entry(f"Sent to the broker for {session}'s opening auction; the broker fills it.",
                           [_cite("0028", "6")] + ([_cite("0098", "4")] if decide == "at_close" else []),
                           time=f"{session}'s open")
        elif (order_type, when) == ("market", "close"):
            backtest = _entry("A market-on-close order: fills at D's stored close, with the run's costs and "
                              "slippage on top. Market fills aren't capped.",
                              [_cite("0096", "2"), _cite("0007"), _cite("0087", "1")], time="D's close")
            paper = _entry("A market-on-close order, Alpaca's closing-auction order, sent by 15:48:30 ET. It fills in "
                           "the closing auction; Alpaca paper simulates that fill.",
                           [_cite("0098", "1"), _cite("0098", "2"), _cite("0098", "7")], time="D's close",
                           differences=("close_fills_simulated",))
        else:
            backtest = _entry(f"Rests through {session} and is judged on {session}'s daily bar: "
                              f"{_DAY_ORDER_TEXT[(order_type, when)]} Unfilled, it expires at {session}'s close.",
                              [_cite("0028", "4")] + ([_cite("0096", "2")] if decide == "at_close" else []),
                              time=f"during {session}")
            paper = _entry(f"Rests at the broker through {session}, which fills it during the session. A partial "
                           "fill keeps the filled quantity; the rest expires at the close.",
                           [_cite("0028", "6")] + ([_cite("0098", "4")] if decide == "at_close" else []),
                           time=f"during {session}")
        rows.append({"order": key, "backtest": backtest, "paper": paper, "live": dict(LIVE)})
    return rows


# -- the steps ---------------------------------------------------------------------------------

def _before_open() -> list[dict[str, Any]]:
    return [
        _step(
            "data", "The data the decision reads",
            _entry("Data through D−1's completed session, from the run's stored inputs.",
                   [_cite("0015"), _cite("0096", "1")], time="through D−1's close"),
            _entry("D−1's nightly data file, written after the daily load and hashed, holding the "
                   "backtest's queries for that one date.",
                   [_cite("0099", "1"), _cite("0099", "2")], time="through D−1's close",
                   differences=("others_through_d",)),
        ),
        _step(
            "decision", "The decision",
            _entry(f"{RUNTIME_DECISION_MINUTES} minutes before D's open: the slots run in order.",
                   [_cite("0015"), _cite("0080", "2"), _cite("0096", "1")], time="09:00 ET"),
            _entry("At 09:00 ET, on D−1's nightly data file: the slots run in order.",
                   [_cite("0099", "7")], time="09:00 ET", differences=("capture_missing",)),
            slots=list(SLOT_ORDER),
        ),
        _step(
            "orders_sent", "When orders are sent",
            _entry("At the decision. Orders work in session D, their quantity fixed at the decision.",
                   [_cite("0028", "2")], time="09:00 ET"),
            _entry("To the broker before the open. A closing sale held for its stop's confirmed cancel is sent by "
                   "09:25 ET.",
                   [_cite("0028", "6"), _cite("0099", "7")], time="by 09:25 ET",
                   differences=("sale_waits_for_stop_change",)),
        ),
        _step(
            "fills", "When each order type fills",
            _entry("Each order type fills as its row says.", [_cite("0015"), _cite("0028", "4")]),
            _entry("Each order type fills as its row says.", [_cite("0028", "6")]),
            orders=_order_fills("before_open"),
        ),
        _step(
            "stops", "Where stops are checked",
            _entry("A stop attached to the entry order rests from the entry's fill and is judged on each daily bar, as "
                   "the Risk rules move it. A stop the Risk rules set on a position with no attached stop rests no order: it is checked at the decision, "
                   "by the author's Risk rule.",
                   [_cite("0015"), _cite("0028", "3"), _cite("0028", "4"), _cite("0028", "6")]),
            _entry("An attached stop rests at the broker, sized to the shares not already being sold, and the "
                   "paper puts it back within a minute if it goes missing. A stop the Risk rules set on a position with no "
                   "attached stop rests no broker order: it is "
                   "checked at the decision, as in the backtest.",
                   [_cite("0015"), _cite("0028", "3"), _cite("0028", "6")],
                   differences=("sale_waits_for_stop_change",)),
        ),
    ]


def _at_close() -> list[dict[str, Any]]:
    return [
        _step(
            "data", "The data the decision reads",
            _entry("Data through D's close. D's stored close is the stand-in for the 15:45 ET price.",
                   [_cite("0096", "1"), _cite("0098", "3")], time="through D's close"),
            _entry("History through D−1 from the nightly data file, plus a stand-in row for D from the deployment's "
                   "live price feed (today Alpaca's IEX feed), reading trades up to 15:45 ET.",
                   [_cite("0099", "2"), _cite("0098", "2"), _cite("0098", "3")], time="cut at 15:45 ET",
                   differences=("stand_in_prices", "live_source_none_refused", "others_through_d")),
            measurement=dict(STAND_IN_MEASUREMENT),
        ),
        _step(
            "decision", "The decision",
            _entry("At D's close, on D's bar: the slots run in order.",
                   [_cite("0096", "1")], time="D's close"),
            _entry("At 15:47 ET, two minutes after the data cut: the slots run in order. On an early close the "
                   "same offsets apply from that day's close, but until Alpaca's early-close cutoff is confirmed "
                   "on paper the session is skipped.",
                   [_cite("0098", "2")], time="15:47 ET",
                   differences=("capture_missing", "stand_ins_late", "early_close_skipped")),
            slots=list(SLOT_ORDER),
        ),
        _step(
            "orders_sent", "When orders are sent",
            _entry("At the decision. A market order at the close fills at D's close; every other order works "
                   "from D+1.",
                   [_cite("0096", "2")], time="D's close"),
            _entry("Market-on-close orders, including closing sales whose stop cancel has confirmed, by 15:48:30 "
                   "ET. Orders for later sessions after D's close.",
                   [_cite("0098", "2"), _cite("0098", "4"), _cite("0098", "5")], time="by 15:48:30 ET",
                   differences=("later_orders_after_close", "sale_waits_for_stop_change")),
        ),
        _step(
            "fills", "When each order type fills",
            _entry("Each order type fills as its row says.", [_cite("0096", "2"), _cite("0028", "4")]),
            _entry("Each order type fills as its row says.", [_cite("0098", "1"), _cite("0098", "7")],
                   differences=("close_fills_simulated",)),
            orders=_order_fills("at_close"),
        ),
        _step(
            "stops", "Where stops are checked",
            _entry("A resting stop is judged on D's bar before the decision: one that D's low reached has sold, and "
                   "the decision sees the position as sold. An attached stop for an entry filled at D's close rests "
                   "from D+1. A stop the Risk rules set on a position with no attached stop rests no order: it is checked at the decision, by the "
                   "author's Risk rule.",
                   [_cite("0096", "5"), _cite("0015"), _cite("0028", "3"), _cite("0028", "6")]),
            _entry("An attached stop rests at the broker, sized to the shares not already being sold, and the "
                   "paper puts it back within a minute if it goes missing. An entry filled at the close gets its stop "
                   "once the fill is reported, working from D+1. A stop the Risk rules set on a position with no "
                   "attached stop rests no broker order: it is checked at "
                   "the decision, as in the backtest.",
                   [_cite("0028", "3"), _cite("0028", "6"), _cite("0098", "4"), _cite("0098", "5")],
                   differences=("sale_waits_for_stop_change",)),
        ),
    ]


_STEPS = {"before_open": _before_open, "at_close": _at_close}


def decision_timeline(decide: str) -> dict[str, Any]:
    """One decision session D's steps under ``decide``, each with its backtest, paper and live entry."""
    if decide not in _STEPS:
        raise ValueError(f"schedule.decide {decide!r} has no decision timeline (ADR 0101)")
    steps = _STEPS[decide]()
    differences = DIFFERENCES[decide]
    cited = {c["record"] for c in (_all_cites(steps, differences) + PAPER_AVAILABILITY[decide]["cites"]
                                   + DEFINITIONS["cites"])}
    timeline = {
        "version": VERSION,
        "decide": decide,
        "title": DECIDE_VALUES[decide]["title"],
        "session": "D",
        "definitions": copy.deepcopy(DEFINITIONS),
        "stages": ["backtest", "paper", "live"],
        "paper": copy.deepcopy(PAPER_AVAILABILITY[decide]),
        "steps": steps,
        "differences": differences,
        "records": sorted(cited | {"0101"}),
    }
    return json.loads(json.dumps(timeline))


def _all_cites(steps: list[dict[str, Any]], differences: list[dict[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for step in steps:
        for stage in ("backtest", "paper"):
            out += step[stage]["cites"]
        out += step.get("measurement", {}).get("cites", [])
        for row in step.get("orders", []):
            out += row["backtest"]["cites"] + row["paper"]["cites"]
    for difference in differences:
        out += difference["cites"]
    return out


def decision_timelines() -> dict[str, Any]:
    """Every decide value's timeline: the document ``tools/build.py`` writes."""
    return {"version": VERSION, "timelines": {decide: decision_timeline(decide) for decide in DECIDE_VALUES}}


__all__ = ["DIFFERENCE_KINDS", "SALE_OUTCOMES", "SLOT_ORDER", "STEP_IDS", "decision_timeline", "decision_timelines"]
