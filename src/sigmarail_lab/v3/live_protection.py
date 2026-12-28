"""Live stop protection: one reconcile per ticker (ADR 0028 rule 6 as amended 2026-12-10, #899).

**The invariant, after each reconcile.** For each ticker whose position has a stop from the
rules, ``stop quantity = held - working sales``, with ``0 <= working sales <= held``. ``held`` is
the broker's shares; working sales are sell orders sent and not finished, those the broker hasn't
acknowledged yet included (LEAN lists an order as open from its submission).

**Every sale waits for the stop to change.** A trim first replaces the stop's quantity with
``held - working - trim``; a closing sale first cancels it. The sale is held until the broker
confirms the change, then sent for the smaller of its decided quantity and ``held - other
working sales``. A stop's size and price are what the broker last confirmed, kept in its record:
LEAN changes its own copy of an order when an update is asked for.

**One change per ticker in flight,** a replace (Alpaca's PATCH) or a cancel, never
cancel-and-place. The reconcile leaves a ticker with a change or a held sale in flight alone;
otherwise it places a missing stop, or replaces a wrong-sized one, at the rules' price. A restored
stop the market has already passed becomes a market sale (``stop_restored_triggered``).

**Restarts.** Held sales and changes in flight are persisted, with the client order ids (LEAN
tags) of what was sent, saved before sending. Everything else is rebuilt from the broker and the
book. Shares the book can't explain halt the deployment (ADR 0012).

**Threading.** LEAN live runs scheduled events on its real-time thread and ``OnOrderEvent`` on
the broker's thread inside the transaction handler's lock. Events are queued and drained by
whoever holds :attr:`Protection.lock`; an event never waits for the lock.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from sigmarail_lab.v3.decision import split_shares

#: ADR 0099 (amended): before the open, a held sale is sent by 09:25 ET or not at all.
BEFORE_OPEN_DEADLINE = (9, 25, 0)
#: ADR 0098 rule 5: at the close, by 15:48:30 ET.
AT_CLOSE_DEADLINE = (15, 48, 30)
#: A placement the broker refused is tried again after this long.
PLACE_RETRY = timedelta(minutes=1)
#: ADR 0028 rule 6, "a change with no answer": after this long, the stop order is read from the
#: broker; until the brokerage can, the ticker is alerted at every minute's pass. A change is
#: never sent again blind.
SPLITS_KEPT = 5  # a ticker's split sessions kept: a ticker splits at most once a session
ANSWER_READ = timedelta(minutes=5)
#: A stop the broker hasn't acknowledged this long is alerted at every minute's pass.
UNACKED_LATE = timedelta(minutes=1)
STOP_TAG = "v3:attach_stop:"
#: Between a stop's tag and a replace's own client id.
REPLACE_MARK = "~r"


def client_ids(tag: str) -> set[str]:
    """The client order ids an order's tag carries: a sale's after ``#``, a stop's after its
    ticker, and a replace's own after ``~r``. Matched exactly, never as a substring (#896)."""
    head, _, replace_id = tag.partition(REPLACE_MARK)
    ids = {replace_id} if replace_id else set()
    if "#" in head:
        ids.add(head.rsplit("#", 1)[1])
    elif head.startswith(STOP_TAG):
        ids.add(head.rsplit(":", 1)[1])
    return ids - {""}


@dataclass(frozen=True)
class BrokerOrder:
    """A stop order as the broker holds it, read directly (#900 item 5)."""

    open: bool  # still resting (not filled, cancelled or expired)
    tag: str  # its client order id: a replace the broker applied carries the replace's own
    quantity: int  # signed, what still rests
    stop_price: float | None
    filled_at: datetime | None = None  # its last fill, if any


@dataclass(frozen=True)
class OpenOrder:
    """An open order. A protective stop's quantity and price are its confirmed ones."""

    order_id: int
    ticker: str
    quantity: int  # signed, what still rests: a sale is negative
    is_stop: bool
    stop_price: float | None = None
    tag: str = ""
    #: The broker has acknowledged it. LEAN refuses, with no event, to change an order it hasn't.
    acknowledged: bool = True


@dataclass
class Waiting:
    """A decision's sale held for its stop's change. ``trace`` is the decision record's."""

    intent: Any  # OrderIntent
    session: date
    trace: dict[str, Any]
    client_id: str | None = None  # saved before the sale is sent
    stop_filled: bool = False

    def to_json(self) -> dict[str, Any]:
        return {"intent": self.intent.to_dict(), "session": self.session.isoformat(), "trace": self.trace,
                "client_id": self.client_id, "stop_filled": self.stop_filled}


@dataclass
class Change:
    """The one stop change in flight for a ticker: a replace to ``target`` at ``price``, or a
    cancel (``target`` 0)."""

    order_id: int
    #: The stop's client order id once the change is applied, which survives a restart: a
    #: replace asks for a new one (``from_tag`` is the stop's before it), so the broker's open
    #: orders tell an applied replace from one still pending; a cancel keeps the stop's.
    tag: str
    target: int
    price: float | None
    at: datetime
    for_sale: bool = False
    #: The request LEAN answers (its index among the order's requests); None after a restart,
    #: when only the broker's events and open orders can answer it.
    request: Any = None
    from_tag: str | None = None
    #: When its five minutes started: asked, or this process's restart (ADR 0028 rule 6).
    clock: datetime | None = None

    @property
    def replacing(self) -> bool:
        """A replace, which asks for a new client id, whatever its target: a reverse split can
        round a replace's target to none, and it is still answered as a replace (#896)."""
        return self.from_tag is not None

    def to_json(self) -> dict[str, Any]:
        return {"tag": self.tag, "target": self.target, "price": self.price, "at": self.at.isoformat(),
                "for_sale": self.for_sale, "from_tag": self.from_tag}


class Desk(Protocol):
    """The algorithm and the broker, as protection sees them."""

    def tickers(self) -> Iterable[str]: ...
    def held(self, ticker: str) -> int: ...
    def open_orders(self) -> list[OpenOrder]: ...
    def stop_price(self, ticker: str) -> float | None: ...  # the rules' stop; None: none
    def stop_due(self, ticker: str) -> bool: ...  # the rules' session for the stop has begun
    def unexplained(self, ticker: str, held: int) -> str | None: ...  # ADR 0012
    def new_client_id(self, ticker: str) -> str: ...
    def place_stop(self, ticker: str, quantity: int, price: float, client_id: str) -> int | None: ...
    def replace_stop(self, order_id: int, quantity: int, price: float, tag: str) -> Any: ...  # the request
    def cancel(self, order_id: int, reason: str) -> Any: ...  # the request
    def change_refused(self, order_id: int, request: Any) -> str | None: ...  # that request's refusal, if any
    def read_order(self, order_id: int) -> BrokerOrder | None: ...  # None: unknown (until #900 item 5)
    def adopt_read(self, order_id: int, order: BrokerOrder) -> None: ...  # the stop as the broker has it
    def events_tagged(self) -> bool: ...  # order events carry the answered request's client id (#900 item 8)
    def restarted(self) -> None: ...  # a new process: what changed while none ran (splits, #896)
    def confirmed(self, order_id: int, quantity: int, price: float, tag: str) -> None: ...  # the stop's new size
    def send_sale(self, waiting: Waiting, quantity: int) -> int | None: ...  # None: refused
    def market_sale(self, ticker: str, quantity: int, client_id: str) -> int | None: ...
    def passed(self, ticker: str, price: float, message: str) -> bool: ...  # the market is through it
    def resolved(self, waiting: Waiting, outcome: str, order_id: int | None = None) -> None: ...
    def note(self, ticker: str, outcome: str, **facts: Any) -> None: ...
    def halt(self, message: str) -> None: ...
    def now(self) -> datetime: ...
    def load(self) -> str | None: ...
    def save(self, payload: str) -> None: ...
    def alert(self, message: str) -> None: ...
    def intent_from(self, data: dict[str, Any]) -> Any: ...


@dataclass
class Protection:
    desk: Desk
    #: The held sales' deadline in their session, (hour, minute, second).
    deadline: tuple[int, int, int] = BEFORE_OPEN_DEADLINE
    held_sales: dict[str, list[Waiting]] = field(default_factory=dict)
    changes: dict[str, Change] = field(default_factory=dict)
    #: Client ids saved before an order is sent and dropped once LEAN has it: one left after a
    #: restart was being sent when the last process stopped.
    placing: dict[str, str] = field(default_factory=dict)
    #: In memory: tickers whose stop placement or change was refused, and when: the next is
    #: asked at the minute's pass after :data:`PLACE_RETRY`.
    refused: dict[str, datetime] = field(default_factory=dict)
    #: Stops this process placed to restore protection: order id -> (ticker, price).
    restoring: dict[int, tuple[str, float]] = field(default_factory=dict)
    #: Tickers asked again at once after a refusal since the last minute's pass.
    reasked: set[str] = field(default_factory=set)
    #: Refusals of a held sale's change, resolved at the next minute's pass: a stop fill reported
    #: after the refusal still makes it ``stop_filled_first`` (ADR 0028 rule 6).
    rejecting: dict[str, str] = field(default_factory=dict)
    #: Stops not yet acknowledged by the broker, and since when.
    unacked: dict[int, datetime] = field(default_factory=dict)
    #: Tickers with shares the book can't explain: no stop action for them.
    suspect: dict[str, str] = field(default_factory=dict)
    #: The same, as seen at the last minute's pass: seen again, the deployment halts.
    sightings: dict[str, str] = field(default_factory=dict)
    halted: bool = False
    loaded: bool = False
    lock: Any = field(default_factory=threading.RLock)
    _events: deque = field(default_factory=deque)
    _dirty: set = field(default_factory=set)
    #: The split sessions whose rescaling the saved sales and changes already hold, per ticker.
    splits_applied: dict = field(default_factory=dict)
    _owner: int | None = None

    # ----- serialised entry points -----------------------------------------------------------

    def load(self) -> None:
        """What the last process left, once; the caller holds the lock."""
        with self.lock:
            self._load()

    def split(self, ticker: str, ratio: float, session: str | None = None) -> None:
        """A split of ``ratio`` new shares per old: the waiting sales and a change in flight, in
        today's shares, as the broker holds its orders (#900 item 10). No stop is changed here:
        only the desk changes stops, and the reconcile resizes them after it (#896). Applied once
        per ``session``: the sessions applied are saved with the sales they rescaled, so a split
        noted again after a restart (its mark in the runtime's state not yet saved) changes
        nothing (#896 review of 87f1068b, a)."""
        with self.lock:
            applied = self.splits_applied.setdefault(ticker, [])
            if session is not None and session in applied:
                return
            if session is not None:
                applied.append(session)
                del applied[:-SPLITS_KEPT]
            held = self.desk.held(ticker)
            kept, gone = [], []
            for waiting in self.held_sales.get(ticker, ()):
                intent = waiting.intent
                waiting.intent = replace(intent, quantity=split_shares(intent.quantity, ratio))
                # ADR 0028 rule 6 (amended, #902): a sale a reverse split rounds to none while
                # shares are still held is resolved with nothing sent; the next decision decides
                # again. With none held, it goes on to ``nothing_held``.
                (gone if intent.quantity and not waiting.intent.quantity and held > 0 else kept).append(waiting)
            if gone:
                if kept:
                    self.held_sales[ticker] = kept
                else:
                    self.held_sales.pop(ticker, None)
            change = self.changes.get(ticker)
            if change is not None:
                # A replace stays one (``Change.replacing``) when its target rounds to none.
                self.changes[ticker] = replace(change, target=split_shares(change.target, ratio),
                                               price=None if change.price is None else change.price / ratio)
            self._dirty.add(ticker)
            self._save()
            for waiting in gone:
                self.desk.resolved(waiting, "split_to_none")

    def run(self, work: Callable[[], Any]) -> Any:
        """Run ``work`` holding the lock (scheduled passes and decisions wait for it), then
        drain what the broker's thread queued meanwhile."""
        with self.lock:
            outer, self._owner = self._owner, threading.get_ident()
            try:
                self._load()
                result = work()
                self._drain()
            finally:
                self._owner = outer
        self._kick()
        return result

    def post(self, handle: Callable[[], str | None]) -> None:
        """An order event: queue it, and handle it now only if the lock is free. ``handle``
        records it and returns the ticker to reconcile."""
        self._events.append(handle)
        self._kick()

    def _kick(self) -> None:
        while self._events or self._dirty:
            if self._owner == threading.get_ident():
                return  # raised inside this thread's own pass (a refusal at submission): drained after it
            if not self.lock.acquire(blocking=False):
                return  # the holder drains it before it lets go, and kicks again after
            try:
                self._owner = threading.get_ident()
                self._load()
                self._drain()
            finally:
                self._owner = None
                self.lock.release()

    def _drain(self) -> None:
        while self._events or self._dirty:
            while self._events:
                ticker = self._events.popleft()()
                if ticker:
                    self._dirty.add(ticker)
            while self._dirty and not self._events:
                self.reconcile(self._dirty.pop())

    # ----- the decision's sales --------------------------------------------------------------

    def guarded(self, ticker: str) -> bool:
        """Whether a sale of ``ticker`` must be held: a stop rests, or a change or held sales
        are in flight."""
        return (ticker in self.held_sales or ticker in self.changes
                or any(o.ticker == ticker and o.is_stop for o in self.desk.open_orders()))

    def hold(self, intent: Any, session: date, trace: dict[str, Any]) -> None:
        waiting = Waiting(intent, session, trace)
        if self._expired(waiting):
            self.desk.resolved(waiting, "after_deadline")  # the stop keeps the position
            return
        self.held_sales.setdefault(intent.symbol, []).append(waiting)
        self._save()

    def cancel_stop(self, order_id: int, reason: str) -> bool:
        """Cancel one resting stop as its ticker's change; the cancel's answer reconciles the
        ticker, which places a new one for the shares held. False while it can't be asked for: a
        change is in flight, or the ticker gets no stop action (ADR 0012)."""
        stop = next((o for o in self.desk.open_orders() if o.order_id == order_id and o.is_stop), None)
        if stop is None or self.halted or stop.ticker in self.suspect or stop.ticker in self.changes:
            return False
        self._change(stop.ticker, stop, 0, None, reason)
        return True

    # ----- the broker's answers --------------------------------------------------------------

    def on_event(self, order_id: int, ticker: str, kind: str, message: str = "", is_stop: bool = False,
                 tag: str | None = None) -> None:
        """``kind``: ``update_confirmed``, ``canceled``, ``filled``, ``partially_filled``,
        ``update_failed``, ``cancel_failed``, ``rejected`` or ``other``. ``is_stop``: the order is
        a protective stop. ``tag``: the client order id the brokerage reports for the answered
        request (#900 item 4), when it does."""
        self._load()  # an answer to a change an earlier process asked for is that change's
        change = self.changes.get(ticker)
        mine = change is not None and change.order_id == order_id
        answer = kind in ("update_confirmed", "update_failed", "cancel_failed", "rejected")
        if mine and tag is not None and answer and tag != change.tag:
            # ADR 0028 rule 6: a late answer to a change already counted as refused is matched
            # by its client id (#900 item 8) and changes nothing by itself: the held sale was
            # already dropped. The stop's record is then set from the broker's order, read again
            # below (#900 item 5), not from this process's last confirmed change.
            # Only a read counts a change refused, and only once events carry client ids
            # (``Desk.events_tagged``): until then no new change can be in flight beside an old
            # one's answer, and one request per order holds.
            mine = False
        if tag is not None and answer and is_stop and (change is None or tag != change.tag):
            order = self.desk.read_order(order_id)
            if order is not None:
                self.desk.adopt_read(order_id, order)  # the reconcile goes on from the broker's order
        if kind in ("canceled", "filled") and (is_stop or mine):
            self.refused.pop(ticker, None)  # a stop that ended is a new fact: protection is restored at once
        if kind in ("filled", "partially_filled") and (is_stop or mine):
            for waiting in self.held_sales.get(ticker, ()):
                waiting.stop_filled = True  # ADR 0028 rule 6: ``stop_filled_first`` if nothing is left
            if ticker in self.held_sales:
                self._save()
        if mine and kind == "update_confirmed" and change.replacing:
            # One request is in flight per order, and none is ever abandoned: this answers it.
            self.desk.confirmed(order_id, change.target, float(change.price or 0.0), change.tag)
            self._end_change(ticker)
        elif mine and kind in ("canceled", "filled"):
            self._end_change(ticker)
        elif mine and kind in ("update_failed", "cancel_failed", "rejected"):
            self._change_refused(ticker, message or kind)
        restore = self.restoring.pop(order_id, None) if kind in ("rejected", "canceled", "filled") else None
        if restore is not None and kind == "rejected":
            self._restore_refused(ticker, restore[1], message)

    def _change_refused(self, ticker: str, message: str) -> None:
        """The broker refused the ticker's change. ADR 0028 rule 6: the held sales aren't sent,
        the stop keeps its size, and the next decision decides again; a stop that filled
        meanwhile instead leaves the sales to be sized again from the new held shares."""
        self._end_change(ticker)
        waiting = self.held_sales.get(ticker)
        if any(w.stop_filled for w in waiting or ()) and ticker not in self.reasked:
            # The stop filled first (ADR 0028 rule 6): the sale is sized again from the new held
            # shares at once, asked once; another refusal waits for the minute's pass.
            self.reasked.add(ticker)
            return
        # Asked again at the next minute's pass, not from the refusal's own event: a broker that
        # refuses every time (a change of its own still pending) is not asked in a loop.
        self.refused[ticker] = self.desk.now()
        if waiting and any(w.stop_filled for w in waiting):
            self.desk.alert(f"{ticker}: the broker refused the stop's change again ({message}); "
                            "asked again at the next minute")
        elif waiting:
            # Resolved at the next minute's pass: a stop fill the broker reports after its
            # refusal still counts as the stop filling first.
            self.rejecting[ticker] = message
        elif not waiting:
            self.desk.alert(f"{ticker}: the broker refused the stop's change ({message})")

    def _read(self, ticker: str, change: Change) -> None:
        """ADR 0028 rule 6, five minutes with no answer: the stop order is read from the broker.
        A fill since the change comes first; then the change shown counts as confirmed;
        otherwise as refused. Unknown until the brokerage can read it: an alert, and no other
        change for the ticker."""
        order = self.desk.read_order(change.order_id)
        what = "replace" if change.replacing else "cancel"
        if order is None:
            self.desk.alert(f"{ticker}: no answer since {change.at:%Y-%m-%d %H:%M:%S} to the stop's {what}; "
                            "no other change is sent")
            return
        if order.filled_at is not None and order.filled_at >= change.at:
            for waiting in self.held_sales.get(ticker, ()):
                waiting.stop_filled = True  # stop_filled_first, as for a fill reported by an event
            if ticker in self.held_sales:
                self._save()
        if not change.replacing and not order.open:
            self._end_change(ticker)  # the stop is gone: the cancel (or a fill) answered it
        elif change.replacing and order.open and order.tag == change.tag:
            self.desk.confirmed(change.order_id, change.target, float(change.price or 0.0), change.tag)
            self._end_change(ticker)
        elif change.replacing and not order.open:
            self._end_change(ticker)  # the stop is gone: the reconcile goes on from what the broker shows
        elif not self.desk.events_tagged():
            # Counted refused, a late answer could be credited to the next change: until order
            # events carry client ids (#900 item 8), the change stays in flight.
            self.desk.alert(f"{ticker}: no answer since {change.at:%Y-%m-%d %H:%M:%S} to the stop's {what}, and "
                            "the broker doesn't show it; no other change is sent")
        else:
            self.desk.adopt_read(change.order_id, order)  # the reconcile goes on from what the broker shows
            self._change_refused(ticker, f"no answer in {ANSWER_READ}, and the broker doesn't show the {what}")

    def _reject_held(self, ticker: str) -> None:
        """ADR 0028 rule 6: the change was refused for a reason other than a stop fill: the held
        sales aren't sent, an alert names the ticker, and the next decision decides again."""
        message = self.rejecting.pop(ticker)
        waiting = self.held_sales.pop(ticker, None)
        if waiting and not any(w.stop_filled for w in waiting):
            self._save()
            for entry in waiting:
                self.desk.resolved(entry, "change_rejected")
            self.desk.alert(f"{ticker}: the broker refused the stop's change ({message}); the held sale isn't sent")
        elif waiting:
            self.held_sales[ticker] = waiting
        else:
            # The session's deadline, which comes first, already expired the held sale.
            self.desk.alert(f"{ticker}: the broker refused the stop's change ({message})")

    def _end_change(self, ticker: str) -> None:
        self.changes.pop(ticker, None)
        self._save()

    def _restore_refused(self, ticker: str, price: float, message: str) -> None:
        self.refused[ticker] = self.desk.now()
        if not self.desk.passed(ticker, price, message):
            self.desk.alert(f"{ticker}: the protective stop at {price} was refused ({message}); "
                            "tried again in a minute")
            return
        # The rules' stop has been hit: the position is sold at market.
        held, working = self._position(ticker)
        shares = held - working
        if shares <= 0:
            return
        client_id = self.desk.new_client_id(ticker)
        self.placing[client_id] = ticker
        self._save()
        order_id = self.desk.market_sale(ticker, shares, client_id)
        self._sent(client_id)
        self.desk.note(ticker, "stop_restored_triggered", stop=price, quantity=shares, order_id=order_id)
        if order_id is None:
            self.desk.alert(f"{ticker}: the market sale for its passed stop at {price} was refused")

    # ----- the reconcile ---------------------------------------------------------------------

    def reconcile_all(self, *, minute: bool = False) -> None:
        self._load()
        orders = self.desk.open_orders()
        tickers = set(self.desk.tickers()) | {o.ticker for o in orders} | set(self.held_sales) | set(self.changes)
        if minute:
            now = self.desk.now()
            self.refused = {t: at for t, at in self.refused.items() if now - at < PLACE_RETRY}
            self.reasked.clear()
            for ticker in sorted(self.held_sales):
                self._expire(ticker)  # the session's deadline comes before the five-minute read
            for ticker, change in list(self.changes.items()):
                refused = self.desk.change_refused(change.order_id, change.request)
                if refused is not None:
                    self._change_refused(ticker, refused)  # LEAN raised no event for it
                elif now - (change.clock or change.at) >= ANSWER_READ:
                    self._read(ticker, change)
            # A refusal heard since the last pass, if no stop fill came with it (rule 6).
            for ticker in list(self.rejecting):
                self._reject_held(ticker)
            acknowledged = {o.order_id for o in orders if o.acknowledged}
            for order in orders:
                if order.is_stop and not order.acknowledged:
                    since = self.unacked.setdefault(order.order_id, now)
                    if now - since >= UNACKED_LATE:
                        self.desk.alert(f"{order.ticker}: the broker hasn't acknowledged stop {order.order_id} "
                                        f"since {since:%H:%M:%S}; its ticker waits")
            self.unacked = {i: t for i, t in self.unacked.items() if i not in acknowledged and
                            any(o.order_id == i for o in orders)}
            self._check_shares(sorted(tickers))
        for ticker in sorted(tickers):
            self.reconcile(ticker)

    def _check_shares(self, tickers: list[str], *, minute: bool = True) -> None:
        """ADR 0012: shares the book can't explain halt the deployment. Seen at two minute
        passes in a row, since a fill can reach the portfolio before its event is handled; seen
        when the process loads, the ticker gets no stop action from then on."""
        for ticker in tickers:
            problem = self.desk.unexplained(ticker, self.desk.held(ticker))
            if problem is None:
                self.suspect.pop(ticker, None)
                self.sightings.pop(ticker, None)
                continue
            self.suspect[ticker] = problem
            seen = minute and self.sightings.get(ticker) == problem
            if minute:
                self.sightings[ticker] = problem
            if self.halted:
                continue
            if seen:
                self.halted = True
                self.desk.halt(problem)
            else:
                self.desk.alert(f"{problem}; no stop is placed or cancelled for it, and the deployment "
                                "halts if it is still so at the next minute (ADR 0012)")

    def _position(self, ticker: str) -> tuple[int, int]:
        orders = [o for o in self.desk.open_orders() if o.ticker == ticker]
        return self.desk.held(ticker), sum(-o.quantity for o in orders if not o.is_stop and o.quantity < 0)

    def reconcile(self, ticker: str) -> None:
        self._load()
        self._expire(ticker)
        if self.halted or ticker in self.suspect or ticker in self.changes:
            return  # unknown shares get no stop action; one change at a time
        held = self.desk.held(ticker)
        orders = [o for o in self.desk.open_orders() if o.ticker == ticker]
        stops = sorted((o for o in orders if o.is_stop), key=lambda o: o.order_id)
        if any(not o.acknowledged for o in stops):
            return  # a placement in flight: changed once the broker has it
        working = sum(-o.quantity for o in orders if not o.is_stop and o.quantity < 0)
        waiting = self.held_sales.get(ticker)
        if waiting and ticker in self.rejecting:
            if any(w.stop_filled for w in waiting):
                del self.rejecting[ticker]  # the stop filled first: the sale is sized from what is held
            elif any(o.ticker == ticker and o.is_stop for o in orders):
                return  # resolved at the minute's pass, unless a stop fill is reported first
            else:
                self._reject_held(ticker)  # no stop rests: resolved now, and the position protected
                waiting = None
        if waiting:
            need = sum(-int(w.intent.quantity) for w in waiting)
            target = max(held - working - need, 0)
            if stops and not self._at(stops, target):
                if ticker not in self.refused:
                    self._change_toward(ticker, stops, target, None, for_sale=True)
                return
            self._send(ticker, waiting, held, working)
            return
        price = self.desk.stop_price(ticker)
        if price is None:
            return  # no stop from the rules
        desired = held - working
        if desired <= 0:
            if stops and ticker not in self.refused:
                self._change(ticker, stops[0], 0, None, "no shares left unsold")
            return
        if not self.desk.stop_due(ticker):
            return  # the rules' session for it hasn't begun (an entry filled at the close: D+1)
        if ticker in self.refused:
            return  # asked again at the next minute's pass
        if not stops:
            self._place(ticker, desired, price)
            return
        if not self._at(stops, desired, price):
            self._change_toward(ticker, stops, desired, price)

    # ----- pieces -----------------------------------------------------------------------------

    def _at(self, stops: list[OpenOrder], target: int, price: float | None = None) -> bool:
        """Whether one stop rests for ``target`` (none for 0), its size known, at ``price``."""
        if target <= 0:
            return not stops
        if len(stops) != 1:
            return False
        (stop,) = stops
        if -stop.quantity != target:
            return False
        return price is None or (stop.stop_price is not None and abs(stop.stop_price - price) < 1e-9)

    def _change_toward(self, ticker: str, stops: list[OpenOrder], target: int, price: float | None,
                       for_sale: bool = False) -> None:
        """The next one change toward one stop for ``target`` shares: an extra stop cancelled
        first, then the stop replaced (or cancelled for 0)."""
        if target <= 0 or len(stops) > 1:
            stop = stops[-1]
            self._change(ticker, stop, 0, None, "a sale closes the position (ADR 0028 rule 6)"
                         if target <= 0 else "one protective stop per position", for_sale)
            return
        (stop,) = stops
        self._change(ticker, stop, target, price if price is not None else stop.stop_price, "", for_sale)

    def _change(self, ticker: str, stop: OpenOrder, target: int, price: float | None, reason: str,
                for_sale: bool = False) -> None:
        change = Change(stop.order_id, stop.tag, target, price, self.desk.now(), for_sale)
        if target > 0:
            # The replace's own client order id, saved before it is sent (ADR 0028 rule 6).
            base = stop.tag.split(REPLACE_MARK, 1)[0]
            change.from_tag, change.tag = stop.tag, f"{base}{REPLACE_MARK}{self.desk.new_client_id(ticker)}"
        self.changes[ticker] = change
        self._save()  # in flight before it is sent
        if target <= 0:
            change.request = self.desk.cancel(stop.order_id, reason)
        else:
            change.request = self.desk.replace_stop(stop.order_id, target, float(price or 0.0), change.tag)

    def _place(self, ticker: str, quantity: int, price: float) -> None:
        client_id = self.desk.new_client_id(ticker)
        self.placing[client_id] = ticker
        self._save()  # the client id before the order
        order_id = self.desk.place_stop(ticker, quantity, price, client_id)
        self._sent(client_id)
        if order_id is None:
            self._restore_refused(ticker, price, "refused at submission")
            return
        self.restoring[order_id] = (ticker, price)

    def _sent(self, client_id: str) -> None:
        self.placing.pop(client_id, None)
        self._save()

    def sending(self, ticker: str) -> str:
        """A client order id for an order about to be sent, saved first (ADR 0028 rule 6)."""
        client_id = self.desk.new_client_id(ticker)
        self.placing[client_id] = ticker
        self._save()
        return client_id

    def sent(self, client_id: str) -> None:
        self._sent(client_id)

    def _send(self, ticker: str, waiting: list[Waiting], held: int, working: int) -> None:
        """The stop no longer covers the held sales' shares: each is sent for the smaller of its
        quantity and the held shares not already selling, its client id saved first."""
        for entry in waiting:
            shares = min(-int(entry.intent.quantity), held - working)
            if shares <= 0:
                self._drop(ticker, entry)
                self.desk.resolved(entry, "stop_filled_first" if entry.stop_filled
                                   else "already_selling" if working > 0 else "nothing_held")
                continue
            entry.client_id = self.desk.new_client_id(ticker)
            self._save()  # a restart finds it sent, and never sends it again
            order_id = self.desk.send_sale(entry, shares)
            self._drop(ticker, entry)
            if order_id is None:
                self.desk.resolved(entry, "sale_refused")
                continue
            working += shares
            self.desk.resolved(entry, "sent", order_id)
        self.reconcile(ticker)  # a refused or smaller sale leaves shares the stop must cover

    def _drop(self, ticker: str, entry: Waiting) -> None:
        left = [w for w in self.held_sales.get(ticker, []) if w is not entry]
        if left:
            self.held_sales[ticker] = left
        else:
            self.held_sales.pop(ticker, None)
        self._save()

    def _expired(self, waiting: Waiting) -> bool:
        now = self.desk.now()
        if waiting.session != now.date():
            return True
        return (now.hour, now.minute, now.second) >= self.deadline

    def _expire(self, ticker: str) -> None:
        waiting = self.held_sales.get(ticker)
        if not waiting:
            return
        expired = [w for w in waiting if self._expired(w)]
        for entry in expired:
            self._drop(ticker, entry)
            self.desk.resolved(entry, "cancel_unconfirmed")  # the stop keeps the position

    # ----- persistence: held sales and changes in flight -----------------------------------------

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        raw = self.desk.load()
        if raw:
            self._restore(json.loads(raw))
        # Splits while no process ran rescale what was restored, and explain the broker's shares.
        self.desk.restarted()
        # ADR 0012 from the first event on: shares an earlier process didn't explain get no stop
        # action here either (the minute's pass halts if they stay so).
        self._check_shares(sorted(set(self.desk.tickers())), minute=False)
        if raw:
            self._save()

    def _restore(self, data: dict[str, Any]) -> None:
        orders = self.desk.open_orders()
        by_tag = {o.tag: o for o in orders if o.tag}
        for ticker, entries in (data.get("held") or {}).items():
            for e in entries:
                waiting = Waiting(self.desk.intent_from(e["intent"]), date.fromisoformat(e["session"]), e["trace"],
                                  e.get("client_id"), bool(e.get("stop_filled")))
                if waiting.client_id is not None:
                    # Saved as sending when the last process stopped: never sent again.
                    sent = next((o for tag, o in by_tag.items() if waiting.client_id in client_ids(tag)), None)
                    self.desk.resolved(waiting, "sent_before_restart", sent.order_id if sent else None)
                    continue
                self.held_sales.setdefault(ticker, []).append(waiting)
        for ticker, c in (data.get("changes") or {}).items():
            from_tag = c.get("from_tag")
            if from_tag and c["tag"] in by_tag:
                continue  # the stop carries the replace's own client id: it was applied
            stop = by_tag.get(from_tag or c["tag"])
            if stop is None:
                continue  # the stop is gone: the change ended
            # Still in flight: never sent again (its answer may yet come to this process, which
            # LEAN then reports for the order), and no other change is sent meanwhile. Its five
            # minutes run from the restart (ADR 0028 rule 6).
            self.changes[ticker] = Change(stop.order_id, c["tag"], c["target"], c.get("price"),
                                          datetime.fromisoformat(c["at"]), bool(c.get("for_sale")),
                                          from_tag=from_tag, clock=self.desk.now())
        self.splits_applied = {t: list(s) for t, s in (data.get("splits") or {}).items()}
        for client_id, ticker in (data.get("placing") or {}).items():
            if not any(client_id in client_ids(tag) for tag in by_tag):
                # Being sent when the last process stopped, and not at the broker: the
                # reconcile protects the ticker from what the broker holds.
                self.desk.alert(f"{ticker}: an order sent as the last process stopped ({client_id}) "
                                "isn't open at the broker")

    def _save(self) -> None:
        payload = {
            "held": {t: [w.to_json() for w in ws] for t, ws in sorted(self.held_sales.items())},
            "changes": {t: c.to_json() for t, c in sorted(self.changes.items())},
            "placing": dict(sorted(self.placing.items())),
        }
        if any(self.splits_applied.values()):
            payload["splits"] = {t: list(s) for t, s in sorted(self.splits_applied.items()) if s}
        self.desk.save(json.dumps(payload, sort_keys=True, default=str))


__all__ = [
    "ANSWER_READ",
    "AT_CLOSE_DEADLINE",
    "BEFORE_OPEN_DEADLINE",
    "STOP_TAG",
    "BrokerOrder",
    "Change",
    "Desk",
    "OpenOrder",
    "Protection",
    "Waiting",
]
