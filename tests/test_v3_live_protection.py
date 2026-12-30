"""Live stop protection (ADR 0028 rule 6 as amended 2026-12-10, #899; #896 redesign).

The holistic review's violations and each point of the amendment get a test here, then the
threading of LEAN live, then a property test: random sequences of decisions, fills, rejections,
the broker's own cancels, refused and lost changes, passed stops, the 09:25 deadline and
restarts, with the invariant checked against the fake broker after every step
(``tests.v3_fake_broker``). ``AlgorithmImports`` is stubbed.
"""

from __future__ import annotations

import random
import threading
import json
import types
from datetime import date, datetime, timedelta

import pytest

from sigmarail_lab.v3.decision import Bar, OrderIntent
from sigmarail_lab.v3.live_protection import (AT_CLOSE_DEADLINE, BEFORE_OPEN_DEADLINE, Protection,
                                              Waiting)
from sigmarail_lab.v3.order_records import has_filled
from tests.test_v3_lean_harness_unpriced import harness  # noqa: F401
from tests.test_v3_lean_live_restart import HELD_KEY, _held_then_down, _restarted, _stop_id, _Store

BUY = OrderIntent("AAA", 5, "moo", "v3:add", attach_stop=44.0)


# --- the holistic review's violations ----------------------------------------------------------


def test_v1_a_stop_the_broker_refuses_is_placed_again_at_the_next_minute(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.refuse.add("stop")
    broker.broker_cancel(31)  # the broker drops the stop; its replacement is refused
    assert broker.stops() == [] and any("refused" in alert for alert in algorithm.alerts)

    algorithm._protection_pass()  # within the minute: not tried in a loop
    assert broker.stops() == []

    broker.refuse.clear()
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_v1_a_stop_rejected_after_it_was_accepted_is_placed_again(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker

    broker.reject(31)
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_v2_a_trim_waits_and_a_refused_replace_sends_nothing_and_alerts(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [OrderIntent("AAA", -4, "moo", "v3:trim")])
    broker = algorithm.broker
    algorithm._decide_session()
    assert broker.updates[-1] == (31, -6, 45.0) and broker.sales() == []  # replaced, not cancelled

    broker.fail_update(31)  # LEAN's copy already shows 6; the broker still has 10
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    # ADR 0028 rule 6: the sale isn't sent, the stop keeps its size, the next decision decides again.
    assert broker.sales() == [] and broker.stops() == [(31, 10, 45.0)] and len(broker.updates) == 1
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "change_rejected"
    assert any("refused the stop's change" in alert for alert in algorithm.alerts)
    broker.check()


def test_a_cancel_the_broker_refuses_with_no_event_is_found_at_the_next_minute(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    algorithm._decide_session()
    broker.refuse_cancel(31)  # LEAN answers the request with an error and raises no event

    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert broker.sales() == [] and broker.stops() == [(31, 10, 45.0)]
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "change_rejected"
    assert any("not cancelable" in alert for alert in algorithm.alerts)
    broker.check()


def test_a_stop_that_partly_fills_before_its_replace_leaves_the_sale_sized_from_what_is_held(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [OrderIntent("AAA", -4, "moo", "v3:trim")])
    broker = algorithm.broker
    algorithm._decide_session()

    broker.fill(31, 7)  # 3 held now; the replace to 6 is refused, below what has filled
    assert broker.cancels == [31] and broker.sales() == []  # the rest of the stop goes first
    broker.confirm_cancel(31)

    # The smaller of the decided 4 and the 3 held, not already selling.
    assert [(s, k) for _, s, k in broker.sales()] == [(3, "moo")] and broker.stops() == []
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "sent"
    broker.check()


def test_v3_a_sale_that_partly_fills_and_then_ends_leaves_the_rest_protected(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    algorithm._decide_session()
    broker.confirm_cancel(31)
    ((sale, _, _),) = broker.sales()

    broker.fill(sale, 4)
    assert broker.stops() == []  # the rest is still selling
    broker.broker_cancel(sale)  # and then ends unsold

    assert [(s, p) for _, s, p in broker.stops()] == [(6, 45.0)]
    broker.check()


def test_v4_a_restart_after_the_deadline_keeps_the_resting_stop_and_replaces_it_if_cancelled(harness):  # noqa: F811
    store = _Store()
    first = _restarted(harness, store=store)
    first._decide_session()
    broker = first.broker
    broker.down()

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 30))
    restarted._protection_pass()
    stop = _stop_id(broker)
    assert broker.sales() == [] and broker.stops() == [(stop, 10, 45.0)]

    broker.confirm_cancel(stop)  # the old process's cancel confirms after all
    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)] and broker.sales() == []
    broker.check()


def test_v7_shares_the_book_cant_explain_halt_the_deployment_with_no_stop_action(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    algorithm._runtime.unexplained_shares = lambda ticker, held, fills, splits=None, points=None: (
        f"{ticker}: the broker holds {held} shares, the stored state 0" if ticker == "AAA" else None)

    algorithm._protection_pass()  # seen once: a fill may reach the portfolio before its event
    assert broker.halts == []
    broker.broker_cancel(31)  # no stop is placed for shares nobody can explain
    assert broker.stops() == []

    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()  # seen again: ADR 0012, the deployment stops instead of guessing

    assert broker.halts == ["AAA: the broker holds 10 shares, the stored state 0"]
    assert broker.stops() == [] and broker.cancels == []


def test_a_restored_stop_the_market_has_passed_becomes_a_market_sale(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.price("AAA", 44.0)  # below the rules' stop at 45
    broker.refuse.add("stop")

    broker.broker_cancel(31)

    assert [(s, k) for _, s, k in broker.sales()] == [(10, "market")] and broker.stops() == []
    assert any("stop_restored_triggered" in alert for alert in algorithm.alerts)
    broker.check()


def test_a_restored_stop_the_broker_rejects_as_passed_becomes_a_market_sale(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.broker_cancel(31)
    stop = _stop_id(broker)

    broker.reject(stop, "stop price must be less than the current price")

    assert [(s, k) for _, s, k in broker.sales()] == [(10, "market")] and broker.stops() == []
    broker.check()


def test_a_stop_refused_for_another_reason_alerts_every_time(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.price("AAA", 50.0)
    broker.refuse.add("stop")
    broker.broker_cancel(31)
    for _ in range(2):
        algorithm.Time += timedelta(minutes=1)
        algorithm._protection_pass()

    assert sum("protective stop at 45.0 was refused" in alert for alert in algorithm.alerts) == 3
    assert broker.sales() == []


def test_an_entry_filled_at_the_close_gets_its_stop_once_the_close_has_passed(harness):  # noqa: F811
    # ADR 0098 rule 4: sent after the close, once the fill is reported; it works from the next
    # session (0096 rule 5). Paper may report a simulated close fill early: the stop waits.
    algorithm = _restarted(harness, held=0, at=(16, 0))
    broker = algorithm.broker
    broker.orders.clear()
    broker.local.clear()
    broker.rest(40, "AAA", 5, None, "v3:add")
    algorithm._orders[40] = {"order_id": 40, "symbol": "AAA", "quantity": 5, "order_type": "moc", "tag": "v3:add",
                             "submitted_for": "2025-06-04", "status": "pending", "fill_price": None,
                             "fill_quantity": 0, "fees": 0.0, "events": [], "attach_stop": 44.0}
    algorithm._rerecord_session = lambda: None
    for security in algorithm.Securities.values():
        security.Exchange.Hours.GetNextMarketClose = lambda t, extended: datetime(t.year, t.month, t.day, 16, 0)

    algorithm.Time = broker.time = datetime(2025, 6, 4, 15, 59)
    broker.fill(40)  # reported early, a minute before the 4th's close
    algorithm._protection_pass()
    assert broker.stops() == []

    algorithm.Time = datetime(2025, 6, 4, 16, 0)
    algorithm._protection_pass()
    assert [(s, p) for _, s, p in broker.stops()] == [(5, 44.0)]
    broker.check()


def test_a_sale_saved_as_sending_is_never_sent_again_after_a_restart(harness):  # noqa: F811
    broker, store = _held_then_down(harness)
    broker.confirm_cancel(31)
    saved = json.loads(store[HELD_KEY])
    saved["held"]["AAA"][0]["client_id"] = "d1-1"  # the process stopped as it sent it
    store[HELD_KEY] = json.dumps(saved)
    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10))
    outcomes = []
    restarted._resolve_held = lambda waiting, outcome, order_id=None: outcomes.append(outcome)

    restarted._protection_pass()

    assert outcomes == ["sent_before_restart"] and broker.sales() == []
    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]  # nothing selling: the stop is back
    broker.check()


def test_an_untagged_open_order_after_a_restart_is_a_working_sale_with_an_alert(harness):  # noqa: F811
    """Upstream's Alpaca brokerage restores open orders with no tag: such a sell stop can't be
    told from a sale, so it is counted as one, never sold beside, and reported once."""
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.orders[31].tag = broker.local[31].Tag = ""

    algorithm._decide_session()
    algorithm._protection_pass()

    assert broker.sales() == [] and broker.cancels == [] and broker.stops() == [(31, 10, 45.0)]
    assert sum("has no tag" in alert for alert in algorithm.alerts) == 1
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "already_selling"


@pytest.mark.parametrize(("deadline", "before", "at"), [
    (BEFORE_OPEN_DEADLINE, (9, 24, 59), (9, 25, 0)), (AT_CLOSE_DEADLINE, (15, 48, 29), (15, 48, 30))])
def test_a_held_sale_expires_at_its_deadline_to_the_second(deadline, before, at):
    now = [datetime(2025, 6, 4, *before)]
    protection = Protection(types.SimpleNamespace(now=lambda: now[0]), deadline=deadline)
    waiting = Waiting(None, date(2025, 6, 4), {})
    assert not protection._expired(waiting)
    now[0] = datetime(2025, 6, 4, *at)
    assert protection._expired(waiting)


def test_a_buy_that_fills_gets_its_attached_stop(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [BUY], held=0)
    broker = algorithm.broker
    broker.orders.clear()
    broker.local.clear()
    algorithm._decide_session()
    ((buy, held),) = [(o.order_id, o.quantity) for o in broker.orders.values() if o.quantity > 0]

    broker.fill(buy)

    assert [(s, p) for _, s, p in broker.stops()] == [(5, 44.0)]
    broker.check()


def test_more_bought_while_a_stop_rests_resizes_it(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=lambda context: [BUY])
    broker = algorithm.broker
    algorithm._decide_session()
    (buy,) = [o.order_id for o in broker.orders.values() if o.quantity > 0]

    broker.fill(buy)
    assert broker.updates[-1] == (31, -15, 44.0)
    broker.check()
    algorithm.Time += timedelta(minutes=3)
    algorithm._protection_pass()
    assert len(broker.updates) == 1  # one change in flight: nothing more asked until it is answered
    broker.confirm_update(31)

    assert broker.stops() == [(31, 15, 44.0)]
    broker.check()


# --- threading (LEAN live: the broker's thread and the real-time thread) ------------------------


def test_an_event_while_a_pass_holds_the_lock_is_queued_and_drained_by_the_holder(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    protection = algorithm._live_protection()
    entered, release, done = threading.Event(), threading.Event(), threading.Event()

    def slow_pass():
        entered.set()
        release.wait(5)

    holder = threading.Thread(target=lambda: protection.run(slow_pass))
    holder.start()
    entered.wait(5)

    def broker_thread():
        broker.broker_cancel(31)  # OnOrderEvent on another thread: must not wait for the lock
        done.set()

    threading.Thread(target=broker_thread).start()
    assert done.wait(5), "the order event waited for the lock"
    assert broker.stops() == []  # queued, not handled yet

    release.set()
    holder.join(5)

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]  # the holder drained it
    broker.check()


def test_an_event_raised_inside_a_pass_on_the_same_thread_is_handled_after_it(harness):  # noqa: F811
    """A refusal at submission raises OnOrderEvent on the submitting thread, inside the pass."""
    algorithm = _restarted(harness)
    broker = algorithm.broker
    protection = algorithm._live_protection()

    def pass_with_an_event():
        broker.broker_cancel(31)
        assert broker.stops() == []  # not reconciled re-entrantly

    protection.run(pass_with_an_event)

    assert [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]


# --- the property test -------------------------------------------------------------------------


TICKERS = {"AAA": 45.0, "SATS": 20.0}  # each position's stop in the book


class World:
    """One account with two tickers, processes that come and go, and a clock. Decisions run
    before the open or at the close (``mode``); the broker may leave orders unacknowledged,
    answers every change it still holds within five minutes, refuses a second change, and
    shares may be bought outside the strategy (ADR 0012)."""

    def __init__(self, harness, rng, mode, extra_actions=(), split_chance=0.3):  # noqa: F811
        self.harness, self.rng, self.store, self.mode = harness, rng, _Store(), mode
        self.extra_actions = list(extra_actions)  # actions made likelier: a world of one kind
        self.split_chance = split_chance
        self.day, self.time = 4, self._start()
        self.decided_day = None  # the last decision's day
        self.read_refusals = 0
        self.splits = 0
        self.entry_splits_down = 0
        self.split_days: set = set()
        self.since_decision: dict[str, float] = {}  # ticker -> its splits' product since the last decision
        # The book as the last decision left it: the tickers held then, and those it entered
        # (ticker -> (shares, attach_stop)); None before a decision, both tickers held.
        self.book_state = None
        self.desk_updates: set = set()  # indices of broker.updates the desk asked for
        self.state = {"fills": [], "splits": {}}
        self.add_stops: dict[str, float] = {}  # ticker -> the stop its last add attaches  # the runtime's saved state, as a restart restores it
        self.picked = []
        self.external: dict[str, int] = {}  # ticker -> minute passes since shares came from outside
        self.suspect_from: dict[str, int] = {}  # ticker -> stop actions before its first pass after
        self.halted = False
        self.fresh = True  # a process started since the last pass: its first minute settles it
        self.log = []
        self.algorithm = self._process(None, held=rng.choice([0, 10]))
        self.broker = broker = self.algorithm.broker
        if broker.positions["AAA"] == 0:
            broker.orders.clear()
            broker.local.clear()
        sats = rng.choice([0, 8])
        broker.positions["SATS"] = sats
        if sats:
            broker.rest(32, "SATS", -sats, TICKERS["SATS"], "v3:attach_stop:4")
            broker.next_id = 32
        broker.acks = rng.random() < 0.5
        # Half the worlds have a brokerage that reads an order as the broker holds it (#900
        # item 5); the others answer "unknown", as today's.
        self.reads = rng.random() < 0.5
        # Half have order events carrying the answered request's client id (#900 item 8): only
        # then may a read count a change refused.
        self.tagged = broker.tags_events = rng.random() < 0.5
        # The broker answers what it holds after a few minutes: sometimes after the five-minute
        # read, so a read meets a change still pending.
        self.delay = timedelta(minutes=rng.choice([3, 5, 8]))
        self._wire_reads(self.algorithm)

    def _wire_reads(self, algorithm):
        protection = algorithm._live_protection()
        desk = protection.desk
        replace_stop = desk.replace_stop

        def asked(order_id, quantity, price, tag):  # the broker's updates the desk sent
            before = len(self.broker.updates)
            result = replace_stop(order_id, quantity, price, tag)
            self.desk_updates.update(range(before, len(self.broker.updates)))
            return result

        desk.replace_stop = asked
        desk.events_tagged = lambda: self.tagged
        if self.reads:
            desk.read_order = lambda order_id: self.broker.read(order_id)
        refused = protection._change_refused

        def counted(ticker, message):  # a change the five-minute read counted refused
            self.read_refusals += message.startswith("no answer in")
            return refused(ticker, message)

        protection._change_refused = counted

    def _start(self):
        return (9, 0) if self.mode == "before_open" else (15, 40)

    def _process(self, broker, **kwargs):
        algorithm = _restarted(self.harness, broker=broker, store=self.store, decide=self._decide,
                               day=self.day, at=self.time, **kwargs)
        self.stops = getattr(self, "stops", None) or dict(TICKERS)
        self._apply_book(algorithm)
        # The runtime's state: saved at each fill, split and decision, restored by a new process.
        runtime = algorithm._runtime
        runtime._held_fills = list(self.state["fills"])
        runtime._held_splits = {t: [dict(p) for p in points] for t, points in self.state["splits"].items()}

        def snapshot(fills, splits=None):
            self.state = {"fills": [*runtime._held_fills, *fills], "splits": dict(splits or {})}
            return {}

        runtime.snapshot = snapshot
        algorithm._state_key = "state"
        algorithm._restore_splits()
        if self.decided_day is not None:  # the state's last decision: splits since it are caught up
            algorithm._runtime.book.decision_date = date(2025, 6, self.decided_day)
        algorithm._runtime.unexplained_shares = lambda ticker, held, fills, splits=None, points=None: (
            f"{ticker}: shares bought outside the strategy" if ticker in self.external else None)
        algorithm._decide_mode = self.mode
        algorithm.CurrentSlice = None
        algorithm._rerecord_session = lambda: None
        algorithm.Debug = algorithm.alerts.append
        self.fresh, self.fresh_at = True, self._now()
        self.external = dict.fromkeys(self.external, 0)  # the new process sees them afresh
        self.suspect_from = {}
        if broker is not None:
            self._wire_reads(algorithm)
        return algorithm

    def _apply_book(self, algorithm):
        book = algorithm._runtime.book
        if self.book_state is None:
            book.positions = {t: types.SimpleNamespace(stop=self.stops[t], stop_attached=True) for t in TICKERS}
            return
        held, entries = self.book_state
        book.positions = {t: types.SimpleNamespace(stop=self.stops[t], stop_attached=True) for t in held}
        book.orders = {t: types.SimpleNamespace(pending_quantity=q, attach_stop=stop) for t, (q, stop) in entries.items()}

    def _decide(self, context):
        # The book takes a split at the next decision (ADR 0015): the rules' stops with it, and
        # the intents are sized from them.
        for ticker, ratio in context.splits.items():
            self.stops[ticker] /= ratio
        self.algorithm._runtime._held_fills = []  # the decision counted them
        intents = [i for t in self.picked for i in self._intents(t)]
        held = [t for t in TICKERS if self.broker.positions.get(t, 0) > 0]
        # A ticker the decision enters is in the book's orders, not its positions, until the next.
        self.add_stops.update({i.symbol: i.attach_stop for i in intents if i.quantity > 0})
        entries = {i.symbol: (i.quantity, i.attach_stop) for i in intents
                   if i.quantity > 0 and i.symbol not in held}
        # An earlier decision's buy that still rests at the broker stays in the book's orders.
        for ticker in TICKERS:
            resting = sum(o.quantity for o in self.broker.orders.values()
                          if o.ticker == ticker and o.quantity > 0 and o.status in ("new", "open"))
            if ticker not in held and ticker not in entries and resting:
                entries[ticker] = (resting, self.add_stops[ticker])
        self.book_state = (held, entries)
        self._apply_book(self.algorithm)
        return intents

    def _now(self):
        return datetime(2025, 6, self.day, *self.time)

    def _intents(self, ticker):
        rng, held = self.rng, self.broker.positions.get(ticker, 0)
        market = "moo" if self.mode == "before_open" else "moc"
        choices = [[], [OrderIntent(ticker, 5, market, "v3:add", attach_stop=self.stops[ticker] - 1)]]
        if held:
            choices += [[OrderIntent(ticker, -held, market, "v3:exit")],
                        [OrderIntent(ticker, -rng.randint(1, held), market, "v3:trim")],
                        [OrderIntent(ticker, -held, market, "v3:a"), OrderIntent(ticker, -held, market, "v3:b")],
                        [OrderIntent(ticker, -rng.randint(1, held), "limit_day", "v3:limit", limit=60.0)]]
        return rng.choice(choices)

    def _advance(self, minutes):
        hour, minute = self.time
        minute += minutes
        self.time = (hour + minute // 60, minute % 60)

    def _pass(self):
        algorithm, broker = self.algorithm, self.broker
        algorithm.Time = self._now()
        broker.answer_old(algorithm.Time, self.delay, self.rng)
        algorithm._protection_pass()
        self.fresh = False
        for ticker in self.external:
            self.external[ticker] += 1
            self.suspect_from.setdefault(ticker, len(broker.stop_actions))

    def step(self):
        rng, broker, algorithm = self.rng, self.broker, self.algorithm
        broker.time = self._now()
        actions = ["minute", "minute", "decide", "confirm", "confirm", "fill", "fill", "reject", "drop", "lose",
                   "fail_update", "refuse_cancel", "restart", "next_day", "refuse", "price", "ack", "external",
                   "split", *self.extra_actions]
        action = rng.choice(actions)
        self.log.append(action)
        if algorithm is None and action not in ("restart", "confirm", "fill", "drop", "lose", "next_day",
                                                "refuse_cancel", "ack", "split"):
            action = "restart"
        if action == "minute":
            self._advance(rng.choice([1, 3, 10, 25]))
            self._pass()
        elif action == "decide":
            self.picked = rng.sample(sorted(TICKERS), rng.randint(1, 2))
            algorithm.Time = self._now()
            if self.mode == "at_close":
                session = algorithm.Time.date()
                algorithm._last_bars = {t: Bar(session, 50.0, 51.0, 49.0, 50.0, 1e5) for t in TICKERS}
            algorithm._decide_session()
            self.decided_day = self.day
            self.since_decision = {}
            self.fresh = False
        elif action == "confirm":
            pending = sorted(broker.pending_cancel) + sorted(broker.pending_update)
            if pending:
                order_id = rng.choice(pending)
                if order_id in broker.pending_cancel:
                    broker.confirm_cancel(order_id)
                else:
                    broker.confirm_update(order_id)
        elif action == "fill":
            orders = sorted(i for i, o in broker.orders.items() if o.status == "open")
            if orders:
                order_id = rng.choice(orders)
                size = abs(broker.orders[order_id].quantity)
                if size:
                    broker.fill(order_id, rng.randint(1, size))
        elif action == "reject":
            orders = sorted(broker.orders)
            if orders:  # an acknowledged order, or (asynchronously) one the broker hasn't acknowledged
                broker.reject(rng.choice(orders), rng.choice(["", "stop price must be below the market"]))
        elif action == "drop":
            orders = sorted(i for i, o in broker.orders.items() if o.status == "open")
            if orders:
                broker.broker_cancel(rng.choice(orders))
        elif action == "lose":
            if broker.pending_cancel:
                broker.pending_cancel.discard(rng.choice(sorted(broker.pending_cancel)))
        elif action == "fail_update":
            if broker.pending_update:
                broker.fail_update(rng.choice(sorted(broker.pending_update)))
        elif action == "refuse_cancel":
            if broker.pending_cancel:
                broker.refuse_cancel(rng.choice(sorted(broker.pending_cancel)))
        elif action == "ack":
            if broker.unacked():
                broker.ack(rng.choice(broker.unacked()))
        elif action == "price":
            ticker = rng.choice(sorted(TICKERS))
            broker.prices[ticker] = rng.choice([0.0, self.stops[ticker] - 2, self.stops[ticker] + 5])
            if algorithm is not None:
                broker.price(ticker, broker.prices[ticker])
        elif action == "split":
            ticker = rng.choice(sorted(TICKERS))
            # At the start of a day, before its decision: to a running process (which may still
            # hold yesterday's sales and a change with no answer), or while none runs, which the
            # next process reads from LEAN's split history (#896 review of e270d661, m-c).
            if self.decided_day != self.day and (ticker, self.day) not in self.split_days \
                    and rng.random() < self.split_chance:
                self.split_days.add((ticker, self.day))  # a ticker splits at most once a day
                # Splits and reverse splits of several ratios, on any size: the fraction left
                # over is paid in cash, and a size of one can round to none.
                ratio = rng.choice([2.0, 3.0, 1.5, 4.0, 0.5, 1 / 3, 2 / 3, 0.25])
                broker.split(ticker, ratio)
                self.splits += 1
                self.since_decision[ticker] = self.since_decision.get(ticker, 1.0) * ratio
                if algorithm is None and self.book_state and ticker in self.book_state[1]:
                    self.entry_splits_down += 1  # an entry since the decision, split while none runs
                if broker.prices.get(ticker):
                    broker.prices[ticker] /= ratio
                    if algorithm is not None:
                        broker.price(ticker, broker.prices[ticker])
        elif action == "external":
            ticker = rng.choice(sorted(TICKERS))
            if ticker not in self.external and rng.random() < 0.15:  # rare: it ends the run
                broker.positions[ticker] = broker.positions.get(ticker, 0) + rng.randint(1, 5)
                self.external[ticker] = 0
        elif action == "restart":
            if algorithm is not None:
                broker.down()
            self.algorithm = self._process(broker)
        elif action == "next_day":
            self.day, self.time = self.day + 1, self._start()
            if algorithm is not None:
                broker.down()
                self.algorithm = None
        elif action == "refuse":
            if broker.refuse:
                broker.refuse.clear()
            else:
                broker.refuse.add("stop")
        if broker.halts:
            self.halted = True

    def exempt(self, ticker):
        """Whether ``ticker``'s held shares may be unprotected now, in a window ADR 0028 rule 6
        allows: a change in flight (the reconcile changes no stop then), a refusal waiting for the next minute's
        pass, a stop the broker hasn't acknowledged, a stop not due before its session, the first
        minute of a process, shares the book can't explain (ADR 0012), or no process at all."""
        # A new process is settled by its first minute's pass: within its first minute only.
        fresh = self.fresh and self._now() == self.fresh_at
        if self.algorithm is None or fresh or self.halted or ticker in self.external:
            return True
        protection = self.algorithm._live_protection()
        if ticker in protection.changes or ticker in protection.refused or ticker in protection.suspect:
            return True
        broker = self.broker
        # A stop the broker hasn't acknowledged can't be changed (LEAN refuses): until the broker
        # acknowledges it, which this one does within its delay and the pass after.
        if any(broker.orders[i].ticker == ticker and broker.orders[i].kind == "stop"
               and self._now() - broker.local[i].Time <= self.delay + timedelta(minutes=25) for i in broker.unacked()):
            return True
        return not protection.desk.stop_due(ticker)

    def check(self):
        """No oversell always; every held share covered outside the allowed windows. No change
        is ever asked of an order with one pending at the broker (ADR 0028 rule 6: one in
        flight, so each answer is its own request's), and shares from outside halt the
        deployment by the second minute's pass, with no stop action after the first."""
        for ticker in TICKERS:
            self.broker.check(ticker, priced=not self.exempt(ticker))
        # A second request on an order follows only a read that counted the first refused,
        # which needs tagged events (ADR 0028 rule 6); LEAN's own split replace never sends one.
        allowed = self.read_refusals if self.reads and self.tagged else 0
        assert self.broker.second_changes <= allowed, "a change asked of an order with one pending"
        # Only the desk changes stops: every update the broker got, the desk asked for.
        foreign = sorted(set(range(len(self.broker.updates))) - self.desk_updates)
        assert not foreign, f"updates the desk didn't ask for: {[self.broker.updates[i] for i in foreign]}"
        # Every split since the last decision is counted once its process has loaded, a ticker
        # entered since included, and one that split while no process ran (m-c).
        if self.algorithm is not None and not self.fresh and self.decided_day is not None and not self.halted:
            noted = {t: r for t, r in self.algorithm._pending_splits.items() if r != 1.0}
            expected = {t: r for t, r in self.since_decision.items() if r != 1.0}
            assert noted == expected, f"splits since the decision: {noted}, not {expected}"
        for ticker, passes in self.external.items():
            if passes >= 2:
                assert self.halted, f"{ticker}: shares from outside, no halt after {passes} passes"
            later = self.broker.stop_actions[self.suspect_from.get(ticker, len(self.broker.stop_actions)):]
            assert all(t != ticker for t, _ in later), f"{ticker}: a stop action for unknown shares: {later}"

    def settle(self):
        """Run a process to quiet: every refusal was reported, then, refusals lifted, protection
        holds exactly with nothing in flight."""
        broker = self.broker
        if self.halted:
            return
        # Refusals are alerted, a held sale's by the next minute's pass (a stop fill reported
        # meanwhile still makes it stop_filled_first).
        refused = set(self.algorithm._live_protection().refused) if broker.refuse and self.algorithm else set()
        broker.refuse.clear()
        if self.algorithm is None:
            self.algorithm = self._process(broker)
        protection = self.algorithm._live_protection()
        moved = False
        for minute in range(90):
            self._advance(1)
            self._pass()
            if broker.halts:
                self.halted = True
                return
            for ticker in refused:
                assert any(ticker in alert for alert in self.algorithm.alerts), f"{ticker}: refused, no alert"
            refused = set()
            for order_id in broker.unacked():
                broker.ack(order_id)
            if not moved and not all(protection.desk.stop_due(t) for t in TICKERS):
                self.day, self.time, moved = self.day + 1, (9, 31), True  # an entry filled at the close
                continue
            if not (broker.pending_cancel or broker.pending_update or protection.changes or protection.refused
                    or broker.unacked() or self.external):
                break
        assert not self.external, f"shares from outside {sorted(self.external)}, and no halt"
        assert not (broker.pending_cancel or broker.pending_update), "never settled"
        # A change whose answer never reached a process (lost by the broker, or given while no
        # process ran) is read from the broker after five minutes (ADR 0028 rule 6); until the
        # brokerage can, it stays in flight, its ticker alerted at every minute's pass.
        unanswered = set(protection.changes)
        assert not (self.reads and self.tagged and unanswered), f"{sorted(unanswered)}: read, still in flight"
        for ticker in unanswered:
            assert any(ticker in a and "no answer since" in a for a in self.algorithm.alerts[-4:]), \
                f"{ticker}: a change with no answer, not alerted"
        for ticker in TICKERS:
            broker.check(ticker, priced=ticker not in unanswered)
            if ticker in unanswered:
                continue
            held = broker.positions.get(ticker, 0)
            selling = sum(s for _, s, _ in broker.sales(ticker))
            assert sum(s for _, s, _ in broker.stops(ticker)) == held - selling, f"{ticker}: not exact"


@pytest.mark.parametrize("seed", range(300))
def test_random_events_and_restarts_never_oversell_and_never_leave_shares_unguarded(harness, seed):  # noqa: F811
    world = World(harness, random.Random(seed), "at_close" if seed % 3 == 0 else "before_open")
    for _ in range(40):
        world.step()
        try:
            world.check()
        except AssertionError as error:
            raise AssertionError(f"seed {seed} ({world.mode}) after {world.log}: {error}") from None
        if world.halted:
            break
    try:
        world.settle()
    except AssertionError as error:
        raise AssertionError(f"seed {seed} ({world.mode}) settling after {world.log}: {error}") from None


# Entries, nights and splits made likelier: a ticker the last decision entered splits while no
# process runs, and the next process counts that split (#896 review of 1e2bb195).
ENTRY_SPLITS = ("decide", "fill", "fill", "next_day", "split", "split", "split", "restart")


@pytest.mark.parametrize("seed", range(150))
def test_random_entries_split_while_down_are_counted_and_stay_guarded(harness, seed):  # noqa: F811
    world = World(harness, random.Random(seed), "at_close" if seed % 3 == 0 else "before_open", ENTRY_SPLITS, 1.0)
    for _ in range(40):
        world.step()
        try:
            world.check()
        except AssertionError as error:
            raise AssertionError(f"seed {seed} ({world.mode}) after {world.log}: {error}") from None
        if world.halted:
            break
    try:
        world.settle()
    except AssertionError as error:
        raise AssertionError(f"seed {seed} ({world.mode}) settling after {world.log}: {error}") from None


# --- the review of 1856b27c (#896) -------------------------------------------------------------


def _trim(context):
    return [OrderIntent("AAA", -4, "moo", "v3:trim")]


def _checked(algorithm, held=10):
    """The runtime's own ADR 0012 check, on the stub book (10 AAA, the stop at 45)."""
    from sigmarail_lab.v3.runtime import StrategyRuntime

    runtime = algorithm._runtime
    runtime.book.positions["AAA"].quantity = held
    runtime.unexplained_shares = types.MethodType(StrategyRuntime.unexplained_shares, runtime)
    return algorithm


@pytest.mark.parametrize("answer_at", [20, 40])
def test_a_a_replace_with_no_answer_is_never_asked_again_and_its_late_answer_is_its_own(harness, answer_at):  # noqa: F811
    algorithm = _restarted(harness, decide=_trim)
    broker = algorithm.broker
    algorithm._decide_session()
    assert broker.updates == [(31, -6, 45.0)]

    for minute in range(1, answer_at):
        algorithm.Time = datetime(2025, 6, 4, 9, 0) + timedelta(minutes=minute)
        algorithm._protection_pass()
        # Review A: never a second change while the first is unanswered; after five minutes, with
        # the order unknown to the brokerage (#900), an alert at every minute (ADR 0028 rule 6).
        assert broker.updates == [(31, -6, 45.0)] and broker.second_changes == 0
        alerted = "AAA: no answer since 2025-06-04 09:00:00 to the stop's replace" in (algorithm.alerts or [""])[-1]
        assert alerted == (minute >= 5)

    broker.confirm_update(31)  # the answer comes at last, to the one request asked
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()
    if answer_at < 25:  # before the deadline: the trim goes, beside a stop for the rest
        assert [(s, k) for _, s, k in broker.sales()] == [(4, "moo")] and broker.stops() == [(31, 6, 45.0)]
    else:  # after it: no sale, and the stop is asked back to the held shares, once answered
        assert broker.sales() == [] and broker.updates[-1] == (31, -10, 45.0)
        broker.confirm_update(31)
        algorithm._protection_pass()
        assert broker.stops() == [(31, 10, 45.0)]
    assert broker.second_changes == 0
    broker.check()


def test_b_a_forward_split_since_the_decision_is_no_unknown_shares_and_keeps_the_stop(harness):  # noqa: F811
    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    # LEAN applies a 2-for-1 split to the holdings and the open stop at once; the book only at
    # the next decision.
    broker.positions["AAA"] = 20
    broker.orders[31].quantity, broker.orders[31].stop = -20, 22.5
    broker.local[31].Quantity, broker.local[31].StopPrice = -20, 22.5
    algorithm._pending_splits = {"AAA": 2.0}
    for minute in (1, 2, 3):
        algorithm.Time = datetime(2025, 6, 4, 9, minute)
        algorithm._protection_pass()

    assert broker.halts == []  # the split explains the shares
    assert broker.stop_actions == [] and broker.stops() == [(31, 20, 22.5)]  # the stop is left as LEAN set it
    broker.check()


def test_minor_2_a_refusal_that_only_mentions_the_stop_price_is_not_a_passed_stop(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.price("AAA", 50.0)  # above the rules' stop at 45
    broker.broker_cancel(31)
    stop = _stop_id(broker)

    broker.reject(stop, "invalid stop price precision")

    assert broker.sales() == []  # nothing sold at market
    assert any("refused" in alert for alert in algorithm.alerts)


def test_minor_3_a_refusal_reported_before_the_stops_fill_is_stop_filled_first(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=_trim)
    broker = algorithm.broker
    algorithm._decide_session()

    broker.fail_update(31)  # the refusal reaches LEAN first...
    broker.fill(31)  # ...then the fill that caused it
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "stop_filled_first"
    assert broker.sales() == []
    broker.check()


def test_minor_4_a_stop_being_cancelled_still_counts_as_the_stop(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    algorithm._decide_session()  # the exit cancels the stop first
    assert broker.cancels == [31]

    (order,) = algorithm._live_protection().desk.open_orders()
    assert order.is_stop and order.tag == "v3:attach_stop:3"  # LEAN's tag isn't overwritten
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()
    assert broker.sales() == [] and broker.cancels == [31]
    broker.check()


def test_minor_5_a_stop_the_broker_never_acknowledges_is_alerted(harness):  # noqa: F811
    algorithm = _restarted(harness)
    broker = algorithm.broker
    broker.acks = True
    broker.broker_cancel(31)  # a new stop is placed, and the broker doesn't acknowledge it
    (stop,) = broker.unacked()
    for minute in (1, 2, 3):
        algorithm.Time = datetime(2025, 6, 4, 9, minute)
        algorithm._protection_pass()

    assert f"AAA: the broker hasn't acknowledged stop {stop} since 09:01:00; its ticker waits" in algorithm.alerts[-1]
    assert broker.stop_actions == [("AAA", "place")]  # and nothing else is asked of it


def test_minor_6_shares_of_a_ticker_the_strategy_doesnt_trade_halt_the_deployment(harness):  # noqa: F811
    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    broker.positions["BBB"] = 5  # bought outside the strategy
    for minute in (1, 2):
        algorithm.Time = datetime(2025, 6, 4, 9, minute)
        algorithm._protection_pass()

    assert len(broker.halts) == 1 and broker.halts[0].startswith("BBB: the broker holds 5 shares")
    assert all(t != "BBB" for t, _ in broker.stop_actions)


def test_minor_6b_an_unguarded_sale_saves_its_client_id_before_it_is_sent(harness):  # noqa: F811
    store = _Store()
    algorithm = _restarted(harness, store=store)
    broker = algorithm.broker
    broker.refuse.add("stop")  # no stop can be placed...
    broker.broker_cancel(31)  # ...and none guards the position
    saved_at_submit = []
    submit = algorithm.MarketOnOpenOrder
    algorithm.MarketOnOpenOrder = lambda *args: (
        saved_at_submit.append(json.loads(store[HELD_KEY])["placing"]), submit(*args))[1]

    algorithm._decide_session()

    ((client_id, ticker),) = saved_at_submit[0].items()
    assert ticker == "AAA"
    ((order_id, shares, kind),) = broker.sales()
    assert (shares, kind) == (10, "moo") and broker.orders[order_id].tag.endswith(f"#{client_id}")
    assert json.loads(store[HELD_KEY])["placing"] == {}  # sent: no longer being sent


# --- ADR 0028 rule 6, a change with no answer (#901) -------------------------------------------


def _reading(algorithm, tagged=True):
    """A brokerage that reads an order as the broker holds it (#900 items 5 and 9) and, with
    ``tagged``, reports each answered request's client id on its event (item 8)."""
    desk = algorithm._live_protection().desk
    desk.read_order = algorithm.broker.read
    desk.events_tagged = lambda: tagged
    algorithm.broker.tags_events = tagged
    return algorithm


def _minutes(algorithm, first, last, day=4):
    for minute in range(first, last + 1):
        algorithm.Time = datetime(2025, 6, day, 9, 0) + timedelta(minutes=minute)
        algorithm._protection_pass()


def test_the_lean_desk_reads_no_order_until_the_brokerage_can(harness):  # noqa: F811
    algorithm = _restarted(harness)
    assert algorithm._live_protection().desk.read_order(31) is None  # "unknown" (#900 item 5)


def test_no_answer_in_five_minutes_and_the_broker_shows_the_change_counts_as_confirmed(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim))
    broker = algorithm.broker
    algorithm._decide_session()  # a trim: the stop's replace to 6 is asked at 09:00
    held = broker.pending_update.pop(31)  # the broker applies it; the answer never reaches LEAN
    broker.orders[31].quantity, broker.orders[31].tag = held[0], broker.pending_tag.pop(31)

    _minutes(algorithm, 1, 4)
    assert broker.sales() == []  # four minutes: still in flight
    _minutes(algorithm, 5, 5)  # read from the broker: it shows the change

    assert [(s, k) for _, s, k in broker.sales()] == [(4, "moo")] and broker.stops() == [(31, 6, 45.0)]
    assert broker.second_changes == 0
    broker.check()


def test_no_answer_in_five_minutes_and_no_change_shown_counts_as_refused(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim))
    broker = algorithm.broker
    algorithm._decide_session()
    broker.pending_update.clear()  # the broker lost it: no answer will come
    broker.pending_tag.clear()

    _minutes(algorithm, 1, 5)

    # As "rejected for another reason": the sale dropped with an alert, the stop as the broker has it.
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "change_rejected"
    assert any("AAA: the broker refused the stop's change (no answer in 0:05:00" in a for a in algorithm.alerts)
    assert broker.sales() == [] and broker.stops() == [(31, 10, 45.0)]
    _minutes(algorithm, 6, 8)
    assert broker.stops() == [(31, 10, 45.0)] and len(broker.updates) == 1  # the stop matches: nothing to change
    broker.check()


def test_no_answer_in_five_minutes_and_a_stop_fill_comes_first(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim))
    broker = algorithm.broker
    algorithm._decide_session()
    broker.pending_update.clear()  # the request is lost...
    broker.pending_tag.clear()
    broker.time = datetime(2025, 6, 4, 9, 2)
    down, broker.algorithm = broker.algorithm, None
    broker.fill(31)  # ...and the stop fills, its event lost too
    broker.algorithm = down

    _minutes(algorithm, 5, 5)

    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "stop_filled_first"
    assert broker.sales() == []
    broker.check()


def test_the_deadline_comes_before_the_five_minutes_and_a_late_confirmation_never_sends(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, at=(9, 22)))
    broker = algorithm.broker
    algorithm._decide_session()  # the exit's cancel is asked at 09:22

    algorithm.Time = datetime(2025, 6, 4, 9, 25)
    algorithm._protection_pass()  # the deadline, three minutes in
    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "cancel_unconfirmed"

    broker.pending_cancel.clear()  # the broker cancelled it; the answer never reaches LEAN
    broker._close(31)
    _minutes(algorithm, 27, 28)  # read at 09:27: the stop is gone, and the sale stays dropped

    assert broker.sales() == [] and [(s, p) for _, s, p in broker.stops()] == [(10, 45.0)]
    broker.check()


def test_after_a_restart_the_five_minutes_run_from_the_restart(harness):  # noqa: F811
    broker, store = _held_then_down(harness)  # the cancel asked at 09:00, still pending
    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10))
    reads = []
    restarted._live_protection().desk.read_order = lambda order_id: reads.append(restarted.Time) or None

    _minutes(restarted, 10, 16)

    assert reads[0] == datetime(2025, 6, 4, 9, 15)  # not 09:05: five minutes from the restart


def test_a_late_answer_to_a_change_counted_as_refused_is_not_credited_to_the_next(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim))
    broker = algorithm.broker
    algorithm._decide_session()
    protection = algorithm._live_protection()
    old_tag = protection.changes["AAA"].tag
    broker.pending_update.clear()
    broker.pending_tag.clear()
    _minutes(algorithm, 1, 5)  # counted as refused
    broker.positions["AAA"] = 12  # more bought: the stop is asked to 12
    broker.orders[31].quantity = -10
    _minutes(algorithm, 6, 7)
    change = protection.changes["AAA"]
    assert change.target == 12 and change.tag != old_tag

    # The old replace's answer arrives late, matched by its client id (#900 item 4).
    protection.on_event(31, "AAA", "update_confirmed", tag=old_tag)

    assert protection.changes["AAA"] is change  # still in flight: nothing credited to it


# --- the review of 147a48cd (#896) -------------------------------------------------------------


def _entry_record(algorithm, order_id, attach_stop, quantity=5):
    algorithm._orders[order_id] = {"order_id": order_id, "symbol": "AAA", "quantity": quantity,
                                   "order_type": "stop_day", "attach_stop": attach_stop, "stop": 46.0,
                                   "status": "pending", "fill_quantity": 0, "submitted_for": "2025-06-04",
                                   "tag": "v3:add", "events": [], "fees": 0.0, "fill_price": None}


def test_r5_1_an_entry_open_at_a_split_keeps_the_stop_its_record_was_rescaled_to(harness):  # noqa: F811
    from sigmarail_lab.v3.decision import Fill

    algorithm = _restarted(harness)
    _entry_record(algorithm, 99, 44.0)  # decided at the close, resting for the next session
    algorithm._note_split("AAA", 2.0, algorithm._rescale_open_orders("AAA", 0.5))  # LEAN, 2-for-1
    algorithm._orders[99]["status"] = "filled"  # it fills after the split
    algorithm._fills_since_decision = [Fill(99, "AAA", 10, 23.0, 0.0, date(2025, 6, 4))]

    assert algorithm._live_protection().desk.stop_price("AAA") == 22.0  # not 11


def test_r5_1_an_entry_filled_before_a_split_has_its_stop_divided(harness):  # noqa: F811
    from sigmarail_lab.v3.decision import Fill

    algorithm = _restarted(harness)
    _entry_record(algorithm, 99, 44.0)
    algorithm._orders[99]["status"] = "filled"  # filled first...
    algorithm._fills_since_decision = [Fill(99, "AAA", 5, 46.0, 0.0, date(2025, 6, 4))]
    algorithm._note_split("AAA", 2.0, algorithm._rescale_open_orders("AAA", 0.5))  # ...then the split

    assert algorithm._live_protection().desk.stop_price("AAA") == 22.0


def test_r5_2_a_stop_out_after_a_split_is_no_unknown_shares(harness):  # noqa: F811
    from sigmarail_lab.v3.decision import Fill

    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    broker.split("AAA", 2.0)  # 10 held become 20; the stop with them
    algorithm._fills_since_decision = [Fill(31, "AAA", -4, 22.0, 0.0, date(2025, 6, 4))]  # after it
    broker.positions["AAA"] = 16
    for minute in (1, 2, 3):
        algorithm.Time = datetime(2025, 6, 4, 9, minute)
        algorithm._protection_pass()

    assert broker.halts == []


def test_r5_2_a_fill_before_the_split_is_in_old_shares(harness):  # noqa: F811
    from sigmarail_lab.v3.decision import Fill

    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    algorithm._fills_since_decision = [Fill(31, "AAA", -4, 44.0, 0.0, date(2025, 6, 3))]  # 6 left...
    broker.positions["AAA"] = 6
    broker.split("AAA", 2.0)  # ...then 12
    algorithm._protection_pass()
    algorithm.Time += timedelta(minutes=1)
    algorithm._protection_pass()

    assert broker.halts == []


def test_r5_7_a_split_survives_a_restart_before_the_next_decision(harness):  # noqa: F811
    from sigmarail_lab.v3.decision import Fill

    algorithm = _restarted(harness)
    saved = []
    algorithm._runtime.snapshot = lambda fills, splits=None: saved.append(splits) or {}
    algorithm._state_key = "state"
    algorithm._fills_since_decision = [Fill(31, "AAA", -4, 44.0, 0.0, date(2025, 6, 4))]
    algorithm._note_split("AAA", 2.0, (), "2025-06-04")
    assert saved[-1] == {"AAA": [{"fills_before": 1, "ratio": 2.0, "session": "2025-06-04"}]}  # saved at the split

    restarted = _restarted(harness, broker=algorithm.broker)
    restarted._runtime._held_splits = saved[-1]  # what the runtime restores from the state
    restarted._restore_splits()

    assert restarted._pending_splits == {"AAA": 2.0}
    assert restarted._split_marks == {"AAA": [{"fills_before": 1, "ratio": 2.0, "session": "2025-06-04",
                                               "rescaled": []}]}


def test_r5_9_a_replace_in_flight_across_a_split_confirms_in_new_shares(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=_trim)
    broker = algorithm.broker
    algorithm._decide_session()  # the stop's replace to 6 at 45
    broker.split("AAA", 2.0)  # the stop 20 at 22.5; LEAN rescales the replace to 12 at 22.5
    broker.confirm_update(31)

    assert (algorithm._orders[31]["quantity"], algorithm._orders[31]["stop"]) == (-12, 22.5)
    (stop,) = [o for o in algorithm._live_protection().desk.open_orders() if o.is_stop]
    assert (-stop.quantity, stop.stop_price) == (12, 22.5) and broker.stops() == [(31, 12, 22.5)]


def test_r5_3_the_deadline_beats_the_read_on_the_same_pass(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, at=(9, 20)))
    broker = algorithm.broker
    algorithm._decide_session()  # the exit's cancel asked at 09:20
    broker.pending_cancel.clear()  # lost
    algorithm.Time = datetime(2025, 6, 4, 9, 25)
    algorithm._protection_pass()

    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "cancel_unconfirmed"


def test_r5_4_without_tagged_events_the_read_never_counts_a_change_refused(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim), tagged=False)
    broker = algorithm.broker
    algorithm._decide_session()
    broker.pending_update.clear()  # lost
    broker.pending_tag.clear()
    _minutes(algorithm, 1, 9)

    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "waiting"  # still in flight
    assert "AAA" in algorithm._live_protection().changes and len(broker.updates) == 1
    assert "the broker doesn't show it; no other change is sent" in algorithm.alerts[-1]


def test_r5_4_a_late_tagged_refusal_of_an_old_change_doesnt_end_the_next(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim))
    broker = algorithm.broker
    algorithm._decide_session()
    protection = algorithm._live_protection()
    old_tag = protection.changes["AAA"].tag
    broker.pending_update.clear()
    broker.pending_tag.clear()
    _minutes(algorithm, 1, 5)  # counted refused
    broker.positions["AAA"] = 12
    broker.orders[31].quantity = -10
    _minutes(algorithm, 6, 7)
    change = protection.changes["AAA"]

    protection.on_event(31, "AAA", "update_failed", "Brokerage failed to update order", is_stop=True, tag=old_tag)

    assert protection.changes.get("AAA") is change


def test_r5_6_the_read_follows_a_replace_to_its_new_order(harness):  # noqa: F811
    algorithm = _reading(_restarted(harness, decide=_trim))
    broker = algorithm.broker
    algorithm._decide_session()
    down, broker.algorithm = broker.algorithm, None
    broker.confirm_update(31)  # applied: Alpaca's old id is ``replaced``; the answer never arrives
    broker.algorithm = down
    assert not broker.read(31, follow=False).open  # the old id alone reads as gone

    _minutes(algorithm, 1, 5)

    assert [(s, k) for _, s, k in broker.sales()] == [(4, "moo")] and broker.stops() == [(31, 6, 45.0)]
    broker.check()


def test_r5_8_client_ids_match_exactly(harness):  # noqa: F811
    from sigmarail_lab.v3.live_protection import client_ids

    assert client_ids("v3:exit#d1-12") == {"d1-12"} and "d1-1" not in client_ids("v3:exit#d1-12")
    assert client_ids("v3:attach_stop:AAA:d1-3~rd1-7") == {"d1-3", "d1-7"}
    broker, store = _held_then_down(harness)
    saved = json.loads(store[HELD_KEY])
    saved["held"]["AAA"][0]["client_id"] = "x-1"  # saved as sending, never reached the broker
    store[HELD_KEY] = json.dumps(saved)

    restarted = _restarted(harness, broker=broker, store=store, at=(9, 10))
    broker.next_id += 1
    broker.rest(broker.next_id, "AAA", -2, None, "v3:exit#x-12")  # another sale is open
    resolved = []
    desk = restarted._live_protection().desk
    desk.resolved = lambda waiting, outcome, order_id=None: resolved.append((outcome, order_id))
    restarted._protection_pass()

    assert resolved == [("sent_before_restart", None)]  # not the sale x-12


# --- the review of e270d661 (#896) -------------------------------------------------------------


def test_r6_1_a_split_changes_no_stop_live_only_the_desk_does(harness):  # noqa: F811
    """LEAN live replaces every open order at a split, from its copy of the order, which keeps a
    refused change's values. The live model's ``ApplySplit`` does nothing: the stop the broker
    holds in new shares stays, and only the desk changes it."""
    algorithm = _restarted(harness, decide=_trim)
    broker = algorithm.broker
    algorithm._decide_session()  # the stop's replace to 6, a sale of 4 held for it
    broker.fail_update(31)  # refused: LEAN's copy keeps 6 at 45
    _minutes(algorithm, 1, 30)  # the deadline passes: the sale is dropped
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    asked = list(broker.updates)
    broker.split("AAA", 2.0)  # 20 held; the broker's stop 20 at 22.5
    _minutes(algorithm, 1, 10, day=5)

    assert broker.updates == asked and broker.second_changes == 0  # no replace from LEAN's copy
    assert broker.stops() == [(31, 20, 22.5)]
    broker.check()


def test_r6_1_the_live_model_is_leans_with_no_order_change_at_a_split(harness):  # noqa: F811
    from tests.v3_fake_broker import LeanDefaultBrokerageModel

    model = harness._live_brokerage_model(LeanDefaultBrokerageModel)
    asked = []
    ticket = types.SimpleNamespace(Quantity=-10, StopPrice=45.0, Update=asked.append)
    model.ApplySplit([ticket], types.SimpleNamespace(SplitFactor=0.5))
    LeanDefaultBrokerageModel().ApplySplit([ticket], types.SimpleNamespace(SplitFactor=0.5))

    assert isinstance(model, LeanDefaultBrokerageModel) and len(asked) == 1  # LEAN's own asks; ours doesn't
    assert harness._live_brokerage_model(LeanDefaultBrokerageModel).__class__ is model.__class__


def test_r6_a_a_split_waits_for_the_protections_lock(harness):  # noqa: F811
    algorithm = _restarted(harness)
    protection = algorithm._live_protection()
    done = threading.Event()
    with protection.lock:
        worker = threading.Thread(target=lambda: (algorithm._on_split("AAA", 0.5, datetime(2025, 6, 4)), done.set()))
        worker.start()
        worker.join(0.2)
        assert not done.is_set()  # LEAN's data thread waits while a pass holds the lock
    worker.join(2)
    assert done.is_set() and algorithm._pending_splits == {"AAA": 2.0}


def test_r6_b_two_splits_before_a_decision_each_rescale_only_the_fills_before_them(harness):  # noqa: F811
    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    broker.split("AAA", 2.0)  # 20, the stop 20 at 22.5
    _entry_record(algorithm, 40, 21.0, quantity=4)  # an entry the book has no record of pending
    broker.rest(40, "AAA", 4, None, "v3:add")
    broker.fill(40, 4)  # bought between the splits: 24
    algorithm.Time = datetime(2025, 6, 5, 9, 0)
    broker.split("AAA", 2.0)  # 48
    for minute in (1, 2, 3):
        algorithm.Time = datetime(2025, 6, 5, 9, minute)
        algorithm._protection_pass()

    assert broker.halts == []
    assert [len(p) for p in algorithm._split_points().values()] == [2]


def test_r6_c_a_split_while_no_process_ran_is_read_from_leans_history(harness):  # noqa: F811
    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    algorithm._runtime.book.decision_date = date(2025, 6, 4)
    broker.down()
    broker.time = datetime(2025, 6, 5, 0, 0)
    broker.split("AAA", 2.0)  # 20 held, the stop 20 at 22.5, while no process runs

    restarted = _checked(_restarted(harness, broker=broker, at=(9, 0), day=5), held=10)
    restarted._runtime.book.decision_date = date(2025, 6, 4)
    for minute in (1, 2, 3):
        restarted.Time = datetime(2025, 6, 5, 9, minute)
        restarted._protection_pass()

    assert broker.halts == [] and restarted._pending_splits == {"AAA": 2.0}
    assert broker.stops() == [(_stop_id(broker), 20, 22.5)]
    broker.check()


def test_r6_c_a_split_the_last_process_noted_is_not_counted_again(harness):  # noqa: F811
    algorithm = _restarted(harness)
    algorithm._runtime.book.decision_date = date(2025, 6, 3)
    algorithm.Time = datetime(2025, 6, 4, 9, 0)
    algorithm.broker.split("AAA", 2.0)
    algorithm._live_protection().load()  # the restart's catch-up meets the split already noted
    algorithm._splits_while_down()

    assert algorithm._pending_splits == {"AAA": 2.0}


def test_r6_reverse_split_never_rounds_a_filled_order_to_unfilled(harness):  # noqa: F811
    algorithm = _restarted(harness)
    algorithm._orders[40] = {"order_id": 40, "symbol": "AAA", "quantity": -10, "fill_quantity": -4,
                             "status": "partially_filled", "order_type": "moc", "events": []}

    algorithm._rescale_open_orders("AAA", 10.0)  # 1-for-10: 6 remaining and 4 filled each round to none

    record = algorithm._orders[40]
    assert (record["quantity"], record["fill_quantity"]) == (0, 0)  # the broker's counts (#896 review of 87f1068b, e)
    assert has_filled(record)  # still filled: a market-on-close fill isn't taken again


def test_r6_a_sale_held_across_a_split_is_sold_in_new_shares(harness):  # noqa: F811
    algorithm = _restarted(harness, decide=_trim)
    broker = algorithm.broker
    algorithm._decide_session()  # the stop's replace to 6 at 45 in flight; a sale of 4 held
    broker.split("AAA", 2.0)  # the broker holds 20, the stop 20 at 22.5, the replace 12 at 22.5
    broker.confirm_update(31)
    algorithm._protection_pass()

    assert [(s, k) for _, s, k in broker.sales()] == [(8, "moo")] and broker.stops() == [(31, 12, 22.5)]
    broker.check()


def test_r6_a_refusal_heard_before_the_deadline_is_alerted_after_it(harness):  # noqa: F811
    """The deadline comes first (m3): a refusal held for the minute's pass is still alerted when
    the deadline has expired the sale it was holding."""
    algorithm = _restarted(harness, decide=_trim, at=(9, 20))
    broker = algorithm.broker
    algorithm._decide_session()  # the replace to 6 asked at 09:20; a sale of 4 held
    algorithm.Time = datetime(2025, 6, 4, 9, 24, 30)
    broker.fail_update(31)  # refused while the sale is held: resolved at the minute's pass
    algorithm.Time = datetime(2025, 6, 4, 9, 25)
    algorithm._protection_pass()

    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "cancel_unconfirmed"
    assert any("AAA: the broker refused the stop's change" in alert for alert in algorithm.alerts)


# --- the review of 1e2bb195 (#896) -------------------------------------------------------------


def _entered_bbb(algorithm):
    """The state after a decision on 2025-06-04 bought 10 BBB (its stop to attach at 40), which
    filled: the book holds the order, the saved fills the fill."""
    from sigmarail_lab.v3.decision import Fill

    book = algorithm._runtime.book
    book.decision_date = date(2025, 6, 4)
    book.orders["BBB"] = types.SimpleNamespace(pending_quantity=10, attach_stop=40.0)
    algorithm._runtime._held_fills = [Fill(5, "BBB", 10, 42.0, 0.0, date(2025, 6, 4))]


def test_r7_1_a_ticker_entered_since_the_decision_that_splits_while_down_is_caught_up(harness):  # noqa: F811
    algorithm = _checked(_restarted(harness))
    broker = algorithm.broker
    _entered_bbb(algorithm)
    broker.positions["BBB"] = 10
    broker.rest(32, "BBB", -10, 40.0, "v3:attach_stop:BBB:x-1")
    broker.price("BBB", 42.0)
    broker.down()
    broker.time = datetime(2025, 6, 5, 0, 0)
    broker.split("BBB", 2.0)  # 20 held, the stop 20 at 20, while no process runs
    broker.prices["BBB"] = 21.0

    restarted = _checked(_restarted(harness, broker=broker, at=(9, 0), day=5), held=10)
    _entered_bbb(restarted)
    restarted._symbols.setdefault("BBB", broker.symbols["BBB"])
    broker.price("BBB", 21.0)
    for minute in (1, 2, 3):
        restarted.Time = datetime(2025, 6, 5, 9, minute)
        restarted._protection_pass()

    assert restarted._pending_splits == {"BBB": 2.0} and broker.halts == []
    assert broker.updates == [] and broker.stops("BBB") == [(_stop_id(broker, "BBB"), 20, 20.0)]  # not 40


def test_r7_2_a_split_rounds_down_as_the_broker_pays_cash_in_lieu(harness):  # noqa: F811
    from sigmarail_lab.v3.decision import split_shares

    assert [split_shares(q, 0.5) for q in (5, -5, 3, -3, 4)] == [2, -2, 1, -1, 2]
    assert split_shares(3, 1 / 3) == 1 and split_shares(-7, 1 / 3) == -2 and split_shares(5, 2.0) == 10
    algorithm = _restarted(harness, decide=lambda context: [OrderIntent("AAA", -3, "moo", "v3:trim")])
    algorithm._decide_session()  # a sale of 3 held for the stop's replace to 7
    protection = algorithm._live_protection()
    protection.split("AAA", 0.5)

    assert protection.held_sales["AAA"][0].intent.quantity == -1  # 1.5: not 2, to even
    assert protection.changes["AAA"].target == 3  # 3.5: not 4


# --- the review of 87f1068b (#896) -------------------------------------------------------------


def test_r8_1_a_partly_filled_stop_through_a_reverse_split_never_oversells(harness):  # noqa: F811
    """Hold 3 under a stop of 3; it sells 1, then a 1-for-2 reverse split: 1 held, the stop's
    remaining 2 is 1 at the broker. The record's remaining shares are the broker's."""
    algorithm = _checked(_restarted(harness, held=3), held=3)
    broker = algorithm.broker
    broker.price("AAA", 50.0)
    algorithm.Time = datetime(2025, 6, 4, 9, 1)
    algorithm._protection_pass()
    broker.fill(31, 1)
    algorithm.Time = datetime(2025, 6, 4, 9, 2)
    algorithm._protection_pass()
    algorithm.Time = broker.time = datetime(2025, 6, 5, 9, 0)
    broker.split("AAA", 0.5)
    for minute in (1, 2, 3):
        algorithm.Time = datetime(2025, 6, 5, 9, minute)
        broker.price("AAA", 100.0)
        algorithm._protection_pass()
        broker.check("AAA")
        for order_id in sorted(broker.pending_update):
            broker.confirm_update(order_id)
        broker.check("AAA")

    assert [o.quantity for o in algorithm._live_protection().desk.open_orders()] == [-1]
    assert broker.updates == [] and broker.stops() == [(31, 1, 90.0)]


def test_r8_1_a_replace_after_a_split_counts_the_brokers_filled_shares(harness):  # noqa: F811
    """A stop of 6 that sold 1, then a 1-for-2 reverse split: the broker's order is 2 filled
    (0 after the split, rounded down) and 2 resting. A replace's whole size counts the broker's
    filled shares, not more."""
    algorithm = _checked(_restarted(harness, held=6), held=6)
    broker = algorithm.broker
    broker.price("AAA", 50.0)
    algorithm.Time = datetime(2025, 6, 4, 9, 1)
    algorithm._protection_pass()
    broker.fill(31, 1)
    algorithm.Time = datetime(2025, 6, 4, 9, 2)
    algorithm._protection_pass()
    algorithm.Time = broker.time = datetime(2025, 6, 5, 9, 0)
    broker.split("AAA", 0.5)  # 2 held, the stop's 5 remaining is 2, its 1 filled is 0
    desk = algorithm._live_protection().desk
    desk.replace_stop(31, 1, 80.0, "v3:attach_stop:3~rtest-1")

    assert broker.updates == [(31, -1, 80.0)]


def test_r8_a_a_split_is_applied_once_across_a_crash_before_its_mark_is_saved(harness):  # noqa: F811
    store = _Store()
    algorithm = _restarted(harness, decide=_trim, store=store)
    broker = algorithm.broker
    algorithm._runtime.book.decision_date = date(2025, 6, 4)
    algorithm._decide_session()  # the stop's replace to 6 in flight; a sale of 4 held

    def crash(*args, **kwargs):
        raise RuntimeError("the process stopped")

    algorithm._state_key = "state"
    algorithm._runtime.snapshot = crash  # the split's mark is never saved
    algorithm.Time = broker.time = datetime(2025, 6, 5, 9, 0)
    with pytest.raises(RuntimeError):
        broker.split("AAA", 2.0)  # the protection saved the sale in new shares first
    broker.down()
    restarted = _restarted(harness, decide=_trim, broker=broker, store=store, at=(9, 5), day=5)
    restarted._runtime.book.decision_date = date(2025, 6, 4)
    restarted._live_protection().load()  # the catch-up reads the split from LEAN's history again

    assert [w.intent.quantity for w in restarted._live_protection().held_sales["AAA"]] == [-8]
    assert restarted._pending_splits == {"AAA": 2.0}


def test_r8_b_the_book_rounds_a_split_down_and_credits_the_fraction_in_cash():
    from sigmarail_lab.v3.state import Position, StateBook

    book = StateBook(cash=1000.0)
    book.positions["AAA"] = Position(5, 10.0, date(2025, 6, 4), 1, 10.0, 10.0, 10.0, stop=9.0)
    book.last_prices["AAA"] = 10.0
    credit = book.split("AAA", 0.5)  # 2.5 new shares at 20: 2 held, half a share paid in cash

    assert book.positions["AAA"].quantity == 2 and book.positions["AAA"].stop == 18.0
    assert credit == 10.0 and book.cash == 1010.0


def test_r8_c_a_fraction_paid_in_cash_is_not_unexplained():
    from sigmarail_lab.v3.runtime import StrategyRuntime
    from sigmarail_lab.v3.state import Position, StateBook

    book = StateBook(cash=0.0)
    book.positions["AAA"] = Position(7, 10.0, date(2025, 6, 4), 1, 10.0, 10.0, 10.0, stop=None)
    runtime = types.SimpleNamespace(book=book)
    unexplained = StrategyRuntime.unexplained_shares

    # 7 held through a 1-for-2 split: the broker holds 3, and pays the half share in cash.
    assert unexplained(runtime, "AAA", 3, splits={"AAA": 0.5}) is None
    assert unexplained(runtime, "AAA", 4, splits={"AAA": 0.5}) is not None
    # A pending entry of 7 is 3 after it: 3 more shares are explained, 4 are not.
    book.positions.clear()
    book.orders["AAA"] = types.SimpleNamespace(pending_quantity=7)
    assert unexplained(runtime, "AAA", 3, splits={"AAA": 0.5}) is None
    assert unexplained(runtime, "AAA", 4, splits={"AAA": 0.5}) is not None


def test_r8_d_the_weighted_world_reaches_an_entry_split_while_down(harness):  # noqa: F811
    reached = 0
    for seed in range(40):
        world = World(harness, random.Random(seed), "at_close" if seed % 3 == 0 else "before_open", ENTRY_SPLITS, 1.0)
        for _ in range(40):
            world.step()
        reached += world.entry_splits_down

    assert reached > 0


def test_r8_e_a_replace_a_split_rounds_to_no_shares_is_answered_and_ends(harness):  # noqa: F811
    """Hold 3 under a stop of 3, trimmed by 2: the stop's replace to 1 in flight. A 1-for-2
    reverse split rounds it to 0: it stays a replace, and its answer ends it."""
    algorithm = _restarted(harness, held=3, decide=lambda context: [OrderIntent("AAA", -2, "moo", "v3:trim")])
    broker = algorithm.broker
    algorithm._decide_session()
    protection = algorithm._live_protection()
    assert protection.changes["AAA"].target == 1
    algorithm.Time = broker.time = datetime(2025, 6, 4, 9, 1)
    broker.split("AAA", 0.5)  # 1 held; the replace is 0 at the broker
    # A broker that confirms it (the fake refuses a size of none): the stop rests with none left.
    _, stop = broker.pending_update.pop(31)
    asked = broker.pending_tag.pop(31)
    broker.orders[31].quantity, broker.orders[31].stop, broker.orders[31].tag = 0, stop, asked
    broker._event(31, harness.OrderStatus.UpdateSubmitted, tag=asked)

    # The replace ended. The sale of 1 left waits for the stop's cancel, then is sent.
    assert protection.changes["AAA"].from_tag is None and protection.changes["AAA"].for_sale  # a cancel
    assert [w.intent.quantity for w in protection.held_sales["AAA"]] == [-1]
    broker.confirm_cancel(31)
    algorithm.Time = datetime(2025, 6, 4, 9, 2)
    algorithm._protection_pass()
    assert [(s, k) for _, s, k in broker.sales()] == [(1, "moo")] and "AAA" not in protection.changes
    broker.check()


def test_r8_e_a_split_that_rounds_the_stop_and_sale_down_is_reconciled_at_once(harness):  # noqa: F811
    """Hold 4 under a stop of 3 and a sale of 1, then a 1-for-4 reverse split: the broker holds
    1, the stop and the sale none. The stop is resized at the split, not at the next minute."""
    algorithm = _restarted(harness, held=4, decide=lambda context: [OrderIntent("AAA", -1, "moo", "v3:trim")])
    broker = algorithm.broker
    algorithm._decide_session()
    broker.confirm_update(31)  # the stop is 3; the sale of 1 is sent
    algorithm.Time = datetime(2025, 6, 4, 9, 1)
    algorithm._protection_pass()
    assert [(s, k) for _, s, k in broker.sales()] == [(1, "moo")] and broker.stops() == [(31, 3, 45.0)]
    broker.split("AAA", 0.25)  # 1 held; the stop's 3 and the sale's 1 round to none

    assert broker.updates[-1] == (31, -1, 180.0)
    broker.confirm_update(31)
    broker.check()


def test_r8_e_a_held_trim_a_split_rounds_to_no_shares_is_resolved_split_to_none(harness):  # noqa: F811
    """Hold 3 under a stop of 3, trimmed by 1: the stop's replace to 2 in flight, the sale held.
    A 1-for-2 reverse split rounds the sale to none: it is resolved ``split_to_none`` (ADR 0028
    rule 6), nothing is sent, and the stop covers the share held."""
    algorithm = _restarted(harness, held=3, decide=lambda context: [OrderIntent("AAA", -1, "moo", "v3:trim")])
    broker = algorithm.broker
    algorithm._decide_session()
    protection = algorithm._live_protection()
    algorithm.Time = broker.time = datetime(2025, 6, 4, 9, 1)
    broker.split("AAA", 0.5)  # 1 held; the replace to 2 is 1 at the broker

    assert algorithm._decisions[0]["held_for_cancel"][0]["outcome"] == "split_to_none"
    assert "AAA" not in protection.held_sales
    broker.confirm_update(31)
    algorithm.Time = datetime(2025, 6, 4, 9, 2)
    algorithm._protection_pass()
    assert broker.sales() == [] and broker.stops() == [(31, 1, 90.0)]
    broker.check()
