"""Backtest and paper run one v3 strategy alike (#927).

One document runs over the same synthetic sessions twice: through the backtest path (the
algorithm's own stop keeping, ``_protect`` and ``_sync_protective_stops``, with cancels and
updates answered at once, as LEAN's backtesting brokerage does) and through the paper decision
path (the live desk and its per-minute protection, ``live_protection``, on the fake broker in
``tests/v3_fake_broker.py``). Both see one market: each session's bar fills the orders and the
stops by one rule, so what is compared is what each path decides and sends, not a fill model.

After every session the two must agree on the decision's intents, the orders sent (side, size,
type and time in force) and the stops resting at the broker (shares and price) when the open
prints, mid-session and at the end of the day. The only differences allowed are the ones an
accepted record names. ADR 0101 rule 3 lists them all, and ``NAMED_DIFFERENCES`` follows it by
hand until 0101's decision timeline is its source. Those that can arise here:

- ADR 0028 rule 6 (as amended for the #896 redesign): live, a sale of a guarded position is sent
  once the broker confirms its stop's cancel or shrink; a backtest sends both at once. Compared
  per session, the orders and stops are the same: only the order of events within the session
  differs.
- ADR 0099 (amended, rule 7): live, a sale whose stop cancel is unconfirmed by 09:25 ET isn't
  sent. The broker here answers at once, so it doesn't arise.
- ADR 0096 rule 5 and 0098 rule 4: an attached stop for an entry filled at the close works from
  the next session. A backtest places it at the fill, and its fill model judges it only from the
  next session's bar. Paper places it at its first protection pass dated the next session, at
  00:00 ET (``stop_due``; LEAN's ``TimeRules.Every`` runs from midnight), so it rests before the
  open prints. Under ``at_close`` the stops are therefore compared when the open prints and
  mid-session, not at the end of the day.
- ADR 0098 rules 2–3: live decides at 15:47 on stand-in rows; a backtest decides on the close.
  The stand-in here is the close itself, so the decision time differs and nothing else.

Those that can't arise here, because the fake broker answers at once, every capture is present
and the strategy sends only market orders:

- Skipped sessions: a capture that is late, missing or fails its hash (ADR 0099 rule 3), and late
  stand-ins (0098 rule 6).
- The other held-sale outcomes (0028 rule 6): ``stop_filled_first``, ``split_to_none``,
  ``stop_restored_triggered`` and the five-minute read of a change with no answer.
- Fills: paper's market-on-close fills are simulated (0098 rule 7). Day limit and stop orders are
  sent after 16:00 and market-at-open orders after 19:00 (0098 rule 4).
- The deploy check: a field whose ``live_source`` is ``none`` (0098 rule 3) is refused before
  deploy, never at run time.

``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import json
import types
from datetime import date, datetime, time
from pathlib import Path

import pytest

from sigmarail_lab.v3.decision import Bar
from sigmarail_lab.v3.runtime import Capture, StrategyRuntime
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.v3_fake_broker import FakeBroker, LeanDefaultBrokerageModel

ROOT = Path(__file__).resolve().parents[1]
SPY_DOC = json.loads((ROOT / "packages/sigmarail-spec/examples/v3/spy-buy-and-hold.json").read_text())
DAYS = [date(2025, 6, d) for d in (2, 3, 4, 5, 6, 9, 10, 11, 12, 13)]

# Each difference ADR 0101 rule 3 allows, with its record. Those that arise here are timings
# within a session, so none changes a per-session comparison; a difference this test finds that
# isn't here is drift between the paths.
NAMED_DIFFERENCES = {
    "0028-6": "a guarded sale is sent on its stop's confirmed cancel or shrink, in the same session",
    "0099-7": "an unconfirmed cancel by 09:25 ET holds the sale; the broker here confirms at once",
    "0096-5/0098-4": "under at_close, an entry filled at the close gets its stop placed at the fill "
                     "(backtest) or at 00:00 ET of the next session (paper); it rests at that session's "
                     "open and works from it in both",
    "0098-2/3": "live decides at 15:47 on stand-in rows; the stand-in is the close here",
    # ADR 0101 rule 3's differences that can't arise here (see this module's docstring).
    "0099-3/0098-6": "a session skipped for a late, missing or mismatched capture or late stand-ins; "
                     "doesn't arise here",
    "0028-6 outcomes": "stop_filled_first, split_to_none, stop_restored_triggered and the five-minute read "
                       "of an unanswered change; doesn't arise here",
    "0098-7/0098-4 fills": "paper's simulated market-on-close fills, and day limit and stop orders after "
                           "16:00 or market-at-open after 19:00; doesn't arise here",
    "0098-3 deploy check": "a live_source none field is refused before deploy, never at run time; "
                           "doesn't arise here",
}


# ----- the strategy -------------------------------------------------------------------------


def ref(ns, field):
    return {"type": "ref", "ns": ns, "field": field}


def lit(value):
    return {"type": "lit", "value": value}


def strategy(decide, *, attach, trim=False):
    """Buy AAA once with half the account; the Risk rules trail the stop 4 under the last close
    and sell all when the close is under the stop. With ``attach`` the entry attaches a stop 10%
    under the decision's close; without it, Risk sets the first stop 5 under the entry price.
    With ``trim``, Risk sells half at the second decision after the entry."""
    doc = json.loads(json.dumps(SPY_DOC))
    session = "open" if decide == "before_open" else "close"
    doc["schedule"] = {"decide": "before_open", "minutes": 30} if decide == "before_open" else {"decide": "at_close"}
    doc["universe"]["query"]["where"]["right"] = lit("AAA")
    doc["universe"]["query"]["fields"]["closeunadj"] = ref("row", "closeunadj")
    doc["params"]["target"]["value"] = 0.5
    buy = {"type": "order", "order_type": "market", "session": session}
    if attach:
        buy["attach_stop"] = {"type": "mul", "left": ref("row", "closeunadj"), "right": lit(0.9)}
    is_side = lambda side: {"type": "eq", "left": ref("order", "side"), "right": lit(side)}
    doc["execution"]["rules"] = [
        {"id": "e_buy", "label": "Buy", "when": is_side("buy"), "then": [buy]},
        {"id": "e_sell", "label": "Sell", "when": is_side("sell"),
         "then": [{"type": "order", "order_type": "market", "session": session}]},
    ]
    trail = {"type": "sub", "left": ref("pos", "last_price"), "right": lit(4)}
    rules = [
        {"id": "r_out", "label": "Under the stop", "priority": 40,
         "when": {"type": "all", "items": [{"type": "is_known", "arg": ref("pos", "stop")},
                                           {"type": "lt", "left": ref("pos", "last_price"), "right": ref("pos", "stop")}]},
         "then": [{"type": "exit_fraction", "fraction": lit(1)}]},
        {"id": "r_first", "label": "First stop", "priority": 30,
         "when": {"type": "not", "item": {"type": "is_known", "arg": ref("pos", "stop")}},
         "then": [{"type": "set_stop", "price": {"type": "sub", "left": ref("pos", "entry_price"), "right": lit(5)}}]},
        {"id": "r_trail", "label": "Trail", "priority": 20,
         "when": {"type": "gt", "left": trail, "right": ref("pos", "stop")},
         "then": [{"type": "set_stop", "price": trail}]},
    ]
    if trim:
        rules.append({"id": "r_trim", "label": "Take half", "priority": 35,
                      "when": {"type": "eq", "left": ref("pos", "days_held"), "right": lit(2)},
                      "then": [{"type": "exit_fraction", "fraction": lit(0.5)}]})
    doc["risk"] = {"rules": rules}
    return doc


# ----- one market, two paths ----------------------------------------------------------------


class World:
    """One path, backtest or paper, over the session bars ``bars`` ({day: (o, h, l, c)})."""

    def __init__(self, harness, doc, bars, *, live, splits=None):  # noqa: F811
        self.harness, self.bars, self.live, self.splits = harness, bars, live, dict(splits or {})
        self.decide = doc["schedule"]["decide"]
        algorithm = self.algorithm = harness.SigmaRailV3Algorithm()
        algorithm._decide_mode = self.decide
        algorithm._anchor = "SPY"
        algorithm._orders, algorithm._invalid_orders = {}, 0
        algorithm._decisions, algorithm._decided_sessions, algorithm._pending_splits = [], set(), {}
        algorithm.alerts = []
        algorithm.Debug = algorithm.Log = algorithm.alerts.append
        algorithm._package = types.SimpleNamespace(strategy=doc, params={})
        algorithm._benchmark = {"symbol": "SPY", "closes": []}
        algorithm._count_record_bytes = lambda *items: None
        algorithm.LiveMode = live
        algorithm.Time = datetime.combine(DAYS[0], time(9))
        capture = Capture.from_json({
            "kind": "sigmarail.universe_capture", "version": 1, "fields": ["ticker", "closeunadj"],
            "members": {d.isoformat(): [{"ticker": "AAA", "closeunadj": bars[d][3]}] for d in bars},
        })
        algorithm._runtime = StrategyRuntime(doc, {}, capture, initial_cash=1000.0)
        algorithm._decide = algorithm._runtime.decide
        broker = self.broker = FakeBroker(algorithm, harness, held={}, first_id=20)
        algorithm.broker = broker
        if live:
            algorithm.BrokerageModel = harness._live_brokerage_model(LeanDefaultBrokerageModel)
            algorithm._split_history = broker.split_history
            algorithm._started_at = algorithm.Time
        hours = algorithm.Securities["SPY"].Exchange.Hours
        hours.GetPreviousTradingDay = lambda t: datetime.combine(DAYS[DAYS.index(t.date()) - 1], time())
        for symbol in broker.symbols.values():
            algorithm.Securities[symbol].GetLastData = lambda ticker=symbol.Value: self._last_data(ticker)
        self.sent = []  # (session, ticker, signed shares, kind) of every order but a stop
        submit = broker._submit

        def logged(symbol, quantity, kind, stop, tag):
            ticket = submit(symbol, quantity, kind, stop, tag)
            if kind != "stop" and ticket.OrderId > 0:
                self.sent.append((algorithm.Time.date().isoformat(), symbol.Value, int(quantity), kind))
            return ticket

        broker._submit = logged
        self.sessions = []

    def _last_data(self, ticker):
        day = self.algorithm.Time.date()
        if ticker != "AAA" or day not in self.bars:
            return None
        o, h, low, c = self.bars[day]
        return types.SimpleNamespace(Open=o, High=h, Low=low, Close=c, EndTime=datetime.combine(day, time(16)))

    def _at(self, day, hour, minute):
        self.algorithm.Time = self.broker.time = datetime.combine(day, time(hour, minute))

    def _bar(self, day):
        o, h, low, c = self.bars[day]
        return Bar(day, o, h, low, c, 1e5)

    def _settle(self):
        """The broker answers every cancel and update; live, the protection acts on the answers
        until nothing is left to ask."""
        for _ in range(8):
            asked = sorted(self.broker.pending_cancel) + sorted(self.broker.pending_update)
            for order_id in sorted(self.broker.pending_cancel):
                self.broker.confirm_cancel(order_id)
            for order_id in sorted(self.broker.pending_update):
                self.broker.confirm_update(order_id)
            if self.live:
                self.algorithm._protection_pass()
            if not asked and not self.broker.pending_cancel and not self.broker.pending_update:
                return

    def _fill(self, kinds, price):
        for order_id, held in sorted(self.broker.orders.items()):
            if held.kind in kinds and held.ticker == "AAA":
                self.broker.fill(order_id, price=price)

    def _stops_hit(self, day, at_open):
        o, _, low, _ = self.bars[day]
        for order_id, held in sorted(self.broker.orders.items()):
            if held.kind == "stop" and held.ticker == "AAA":
                if at_open and o <= held.stop:
                    self.broker.fill(order_id, price=o)  # a gap through the stop fills at the open
                elif not at_open and low <= held.stop:
                    self.broker.fill(order_id, price=held.stop)

    def _stops(self):
        return sorted((shares, price) for _, shares, price in self.broker.stops())

    def _decide_on(self, day, data_day):
        self.algorithm._last_bars = {"AAA": self._bar(data_day)}
        self.algorithm._decide_session()
        self._settle()

    def session(self, day):
        """One session: the decision where the schedule puts it, the market's fills, and what
        then rests."""
        # Live, the protection pass runs every minute from 00:00 of each session's day: LEAN's
        # TimeRules.Every yields from midnight on every day DateRules.EveryDay(anchor) lists.
        self._at(day, 0, 0)
        self._settle()
        self._at(day, 9, 0)
        if day in self.splits:
            # At the start of the day, before any decision or fill; the bars from today are in
            # new shares, as LEAN's raw data is.
            self.broker.split("AAA", self.splits[day])
            self._settle()
        if self.decide == "before_open":
            self._decide_on(day, DAYS[DAYS.index(day) - 1])
        at_open = self._stops()  # what rests when the open prints
        self._at(day, 9, 30)
        self._stops_hit(day, at_open=True)
        if self.decide == "before_open":
            self._fill(("moo",), self.bars[day][0])
        self._settle()
        self._at(day, 12, 0)
        working = self._stops()  # the stops the session's bar judges
        self._stops_hit(day, at_open=False)
        self._settle()
        if self.decide == "at_close":
            self._at(day, 15, 47) if self.live else self._at(day, 16, 0)
            self._decide_on(day, day)
            self._at(day, 16, 0)
            self._fill(("moc",), self.bars[day][3])
            self._settle()
        decision = self.algorithm._decisions[-1] if self.algorithm._decisions else {}
        self.sessions.append({
            "session": day.isoformat(),
            "intents": decision.get("intents") if decision.get("session") == day.isoformat() else None,
            "sent": [s[1:] for s in self.sent if s[0] == day.isoformat()],
            "at_open": at_open,
            "working": working,
            # 0096 rule 5: under at_close a stop placed at the close works only from the next
            # session. Only an entry filled at the close needs this, but the end-of-day stops are
            # skipped for every at_close session; a wrong stop still shows in the next session's
            # at_open and working, which are compared in every session.
            "stops": self._stops() if self.decide == "before_open" else None,
            "held": self.broker.positions.get("AAA", 0),
        })


def run_both(harness, doc, bars, days, splits=None):  # noqa: F811
    backtest = World(harness, doc, bars, live=False, splits=splits)
    paper = World(harness, doc, bars, live=True, splits=splits)
    for day in days:
        backtest.session(day)
        paper.session(day)
    return backtest, paper


def assert_parity(backtest, paper):
    """Every session alike; a difference names its session and what differs."""
    for b, p in zip(backtest.sessions, paper.sessions, strict=True):
        for key in ("intents", "sent", "at_open", "working", "stops", "held"):
            assert b[key] == p[key], (
                f"{b['session']}: {key} differ: backtest {b[key]!r}, paper {p[key]!r}. No accepted record names "
                f"this difference; the named ones are {sorted(NAMED_DIFFERENCES)} (see this module's docstring)")
    assert paper.broker.halts == [] and backtest.broker.halts == []


# ----- the sessions -------------------------------------------------------------------------

# Up four sessions, then down through every stop.
BARS = {
    DAYS[0]: (50.0, 50.5, 49.5, 50.0),
    DAYS[1]: (50.0, 51.5, 49.8, 51.0),
    DAYS[2]: (51.0, 53.0, 50.8, 52.5),
    DAYS[3]: (52.5, 55.0, 52.0, 54.5),
    DAYS[4]: (54.5, 56.0, 54.0, 55.5),
    DAYS[5]: (55.5, 55.8, 53.0, 53.2),
    DAYS[6]: (53.0, 53.1, 49.0, 49.5),
    DAYS[7]: (49.5, 50.0, 47.0, 47.5),
    DAYS[8]: (47.5, 48.0, 46.0, 46.5),
    DAYS[9]: (46.5, 47.0, 45.5, 46.0),
}


@pytest.mark.parametrize("decide", ["before_open", "at_close"])
def test_an_attached_stop_moved_by_set_stop_rests_alike(harness, decide):  # noqa: F811
    backtest, paper = run_both(harness, strategy(decide, attach=True), BARS, DAYS[1:])

    assert_parity(backtest, paper)
    stops = [s["working"] for s in backtest.sessions]
    assert any(stops) and len({tuple(s) for s in stops if s}) > 1, f"the stop rested and moved: {stops}"


@pytest.mark.parametrize("decide", ["before_open", "at_close"])
def test_a_set_stop_only_stop_rests_nowhere_on_either_path(harness, decide):  # noqa: F811
    backtest, paper = run_both(harness, strategy(decide, attach=False), BARS, DAYS[1:])

    assert_parity(backtest, paper)
    assert all(not s["working"] and not s["stops"] for s in backtest.sessions)
    assert any(s["sent"] and s["sent"][0][1] < 0 for s in backtest.sessions), "Risk sold at a decision"


@pytest.mark.parametrize("decide", ["before_open", "at_close"])
def test_a_trim_of_a_guarded_position_sends_and_shrinks_alike(harness, decide):  # noqa: F811
    # ADR 0028 rule 6: paper shrinks the stop and sends the sale on the broker's confirmation; a
    # backtest sends both at once. Per session, the same sale and the same stop.
    backtest, paper = run_both(harness, strategy(decide, attach=True, trim=True), BARS, DAYS[1:])

    assert_parity(backtest, paper)
    trims = [s for s in backtest.sessions if s["sent"] and s["sent"][0][1] < 0]
    assert trims, "Risk trimmed the guarded position"


# A 2-for-1 split on the fifth session: from it, prices and shares are in new shares.
SPLIT_DAY = DAYS[5]
SPLIT_BARS = {d: (bar if d < SPLIT_DAY else tuple(round(p / 2, 2) for p in bar)) for d, bar in BARS.items()}


@pytest.mark.parametrize("decide", ["before_open", "at_close"])
def test_a_split_rescales_the_resting_stop_alike(harness, decide):  # noqa: F811
    backtest, paper = run_both(harness, strategy(decide, attach=True), SPLIT_BARS, DAYS[1:], splits={SPLIT_DAY: 2.0})

    assert_parity(backtest, paper)
    at_split = next(s for s in backtest.sessions if s["session"] == SPLIT_DAY.isoformat())
    assert at_split["working"] and at_split["working"][0][0] % 2 == 0, f"the stop rests in new shares: {at_split}"
