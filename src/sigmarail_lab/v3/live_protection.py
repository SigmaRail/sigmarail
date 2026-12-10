"""Live stop protection: one state per ticker, one idempotent reconcile (ADR 0028 rule 6 as
amended; #896 redesign).

The broker's open orders and the shares held are the truth, read at every pass:

* ``h``: shares held; ``w``: working sales (open sell orders that are not protective stops);
* ``s``: the resting protective stops' quantity (a stop whose cancel is pending still rests);
* ``p``: the stop price the position should have (:meth:`Desk.stop_price`).

Two invariants hold after every reconcile, for a ticker with a known stop price:
**protection** ``s + w >= h`` (held shares are covered by a stop or a sale), and **no
oversell** ``s + w <= h``. A sale that would break the second waits (CANCELLING) until the
broker confirms the stop's shrink or cancel; that is the only state kept across restarts.

States, read off the truth: PROTECTED (a stop rests for ``h - w``), CANCELLING (sales wait for
the stop to shrink), SELLING (``w >= h``, no stop), BARE (``h - w > s``, nothing waiting: fixed
by the same reconcile at once).

Threading: LEAN live runs scheduled events on its real-time thread and ``OnOrderEvent`` on the
broker's thread inside the transaction handler's lock, which order submission also takes. So
events are queued and drained by whoever holds :attr:`Protection.lock`; an event never waits for
the lock (:meth:`Protection.post`), and a holder drains what arrived before it lets go.
"""

from __future__ import annotations

import json
import threading
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Protocol

#: ADR 0099 (amended): a sale waiting on its stop is sent by 09:25 ET or not at all.
DEADLINE = (9, 25)
#: A shrink or cancel request not confirmed within this long is asked for again.
REQUEST_RETRY = timedelta(minutes=1)


@dataclass
class Request:
    """A stop's resize or cancel the broker hasn't confirmed. LEAN changes its own copy of the
    order when the update is asked for, so until the broker confirms, the stop is counted at
    ``before``, the size it rests at there."""

    ticker: str
    target: int  # 0: a cancel
    at: datetime
    before: int
    price: float | None = None


@dataclass(frozen=True)
class OpenOrder:
    """An open broker order, as LEAN's ``GetOpenOrders()`` has it."""

    order_id: int
    ticker: str
    quantity: int  # signed: a sale is negative
    is_stop: bool  # a protective stop (tag ``v3:attach_stop:``)
    stop_price: float | None = None


@dataclass
class Waiting:
    """A decision's sale waiting for the stop to shrink. ``trace`` is the decision record's."""

    intent: Any  # OrderIntent
    session: date
    trace: dict[str, Any]

    def to_json(self) -> dict[str, Any]:
        return {"intent": self.intent.to_dict(), "session": self.session.isoformat(), "trace": self.trace}


class Desk(Protocol):
    """The algorithm, as protection sees it."""

    def tickers(self) -> Iterable[str]: ...  # every ticker that may hold shares
    def held(self, ticker: str) -> int: ...
    def open_orders(self) -> list[OpenOrder]: ...
    def stop_price(self, ticker: str) -> float | None: ...
    def place_stop(self, ticker: str, quantity: int, price: float) -> int | None: ...
    def update_stop(self, order_id: int, quantity: int, price: float) -> None: ...
    def cancel(self, order_id: int, reason: str) -> None: ...
    def send_sale(self, waiting: Waiting, quantity: int) -> int | None: ...  # None: refused
    def resolved(self, waiting: Waiting, outcome: str, order_id: int | None = None) -> None: ...
    def now(self) -> datetime: ...
    def load(self) -> str | None: ...
    def save(self, payload: str) -> None: ...
    def alert(self, message: str) -> None: ...
    def intent_from(self, data: dict[str, Any]) -> Any: ...


@dataclass
class Protection:
    desk: Desk
    #: The decision time rule: a waiting sale expires at :data:`DEADLINE` of its session
    #: (``before_open``), or only when its session ends (None).
    deadline: tuple[int, int] | None = DEADLINE
    cancelling: dict[str, list[Waiting]] = field(default_factory=dict)
    #: In memory only: the resizes and cancels the broker hasn't confirmed, by order id.
    requested: dict[int, Request] = field(default_factory=dict)
    #: Tickers whose stop placement was refused, and when: retried at the next minute's pass.
    refused: dict[str, datetime] = field(default_factory=dict)
    alerted: dict[str, date] = field(default_factory=dict)
    #: Stops whose size at the broker this process knows: placed here, or resized here and
    #: confirmed. An adopted stop may still take a resize an earlier process asked for, which
    #: LEAN never shows; its size is asserted again before a sale is sent beside it.
    trusted: set[int] = field(default_factory=set)
    loaded: bool = False
    lock: Any = field(default_factory=threading.RLock)
    _events: deque = field(default_factory=deque)
    _dirty: set = field(default_factory=set)
    _owner: int | None = None  # the thread holding the lock for a pass

    # ----- serialised entry points -----------------------------------------------------------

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
        updates the order records and returns the ticker to reconcile."""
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

    # ----- requests and events -------------------------------------------------------------

    def hold(self, intent: Any, session: date, trace: dict[str, Any]) -> None:
        """A decision's sale of a guarded ticker waits here; reconcile sends it when it can."""
        waiting = Waiting(intent, session, trace)
        if self._expired(waiting):
            self.desk.resolved(waiting, "after_deadline")  # the stop keeps the position
            return
        self.cancelling.setdefault(intent.symbol, []).append(waiting)
        self._save()

    def guarded(self, ticker: str) -> bool:
        """Whether a sale of ``ticker`` must go through :meth:`hold`: a stop rests or sales wait."""
        return ticker in self.cancelling or any(o.ticker == ticker and o.is_stop for o in self.desk.open_orders())

    def on_event(self, order_id: int, status: str) -> None:
        """``status`` is LEAN's: an update the broker accepted, or an order that ended, is no
        longer waited on. A fill leaves a resize asked for, which still applies to the rest."""
        request = self.requested.get(order_id)
        if status in ("canceled", "filled", "rejected"):
            self.trusted.discard(order_id)
        if request is None:
            return
        if status in ("canceled", "filled", "rejected") or (status == "update_submitted" and request.target > 0):
            del self.requested[order_id]
            if status == "update_submitted":
                self.trusted.add(order_id)

    def on_refused(self, ticker: str) -> None:
        self.refused[ticker] = self.desk.now()

    # ----- the reconcile ---------------------------------------------------------------------

    def reconcile_all(self, *, minute: bool = False) -> None:
        self._load()
        for ticker in list(self.cancelling):
            self._expire(ticker)
        orders = self.desk.open_orders()
        if minute:
            now = self.desk.now()
            self.refused = {t: at for t, at in self.refused.items() if now - at < REQUEST_RETRY}
            open_ids = {o.order_id for o in orders}
            for order_id, request in list(self.requested.items()):
                if order_id not in open_ids:
                    del self.requested[order_id]  # it ended at the broker
                elif now - request.at >= REQUEST_RETRY:
                    # Not confirmed in a minute: forgotten, and reconcile asks again for what is
                    # still needed, from the stop's confirmed size and today's shares.
                    del self.requested[order_id]
        tickers = set(self.desk.tickers()) | {o.ticker for o in orders} | set(self.cancelling)
        for ticker in sorted(tickers):
            self.reconcile(ticker)

    def reconcile(self, ticker: str) -> None:
        self._load()
        self._expire(ticker)
        held = self.desk.held(ticker)
        orders = [o for o in self.desk.open_orders() if o.ticker == ticker]
        stops = sorted((o for o in orders if o.is_stop), key=lambda o: o.order_id)
        working = sum(-o.quantity for o in orders if not o.is_stop and o.quantity < 0)
        resting = sum(self._size(o) for o in stops)
        free = held - working
        waiting = self.cancelling.get(ticker)
        if waiting:
            need = sum(-int(w.intent.quantity) for w in waiting)
            target = max(free - need, 0)
            pending = [o for o in stops if o.order_id in self.requested]
            unsure = [o for o in stops if o.order_id not in self.trusted]
            if resting > target or pending or unsure:
                self._shrink(stops, target)
                return
            self._send(ticker, waiting, free - resting, working)
            return
        price = self.desk.stop_price(ticker)
        if free <= 0:
            for stop in stops:
                self._want(stop, 0, None, "no shares left unsold")
            return
        if price is None:
            if not stops and held > 0 and self.alerted.get(ticker) != self.desk.now().date():
                self.alerted[ticker] = self.desk.now().date()
                self.desk.alert(f"{ticker}: {held} shares held with no stop price known; no stop placed")
            return
        if not stops:
            if ticker in self.refused:
                return  # retried at the next minute's pass
            placed = self.desk.place_stop(ticker, free, price)
            if placed is not None:
                self.trusted.add(placed)
            else:
                self.on_refused(ticker)
                self.desk.alert(f"{ticker}: the protective stop was refused; tried again in a minute")
            return
        keep, extra = stops[0], stops[1:]
        for stop in extra:
            self._want(stop, 0, None, "one protective stop per position")
        if (-keep.quantity != free or keep.stop_price is None or abs(keep.stop_price - price) > 1e-9
                or keep.order_id not in self.trusted or keep.order_id in self.requested):
            # Resized and moved to the position's, or an adopted stop's size asserted once.
            self._want(keep, free, price)

    # ----- pieces -----------------------------------------------------------------------------

    def _size(self, stop: OpenOrder) -> int:
        """The most shares a stop may guard at the broker: an unconfirmed resize may yet land."""
        request = self.requested.get(stop.order_id)
        return max(-stop.quantity, request.before) if request is not None else -stop.quantity

    def _shrink(self, stops: list[OpenOrder], target: int) -> None:
        """Ask for the stops to cover no more than ``target``: the first is resized to it, the
        rest cancelled. A stop this process can't be sure of is asserted at its share."""
        left = target
        for stop in stops:
            size = -stop.quantity
            if left <= 0:
                self._want(stop, 0, None, "a sale closes the position (ADR 0028 rule 6)")
            elif size > left or stop.order_id not in self.trusted or stop.order_id in self.requested:
                keep = min(size, left)
                self._want(stop, keep, stop.stop_price)
                left -= keep
            else:
                left -= size

    def _want(self, stop: OpenOrder, target: int, price: float | None, reason: str = "") -> None:
        """Ask for ``stop`` to guard ``target`` shares at ``price`` (0: its cancel), unless the
        same is already asked for. A different ask replaces it."""
        request = self.requested.get(stop.order_id)
        if request is not None and request.target == target and (
                target == 0 or price is None or request.price is None or abs(request.price - price) < 1e-9):
            return
        before = max(-stop.quantity, request.before, request.target) if request is not None else -stop.quantity
        self._ask(stop.order_id, Request(stop.ticker, target, self.desk.now(), before, price), reason)

    def _ask(self, order_id: int, request: Request, reason: str = "") -> None:
        request.at = self.desk.now()
        self.requested[order_id] = request
        if request.target <= 0:
            self.desk.cancel(order_id, reason or "a sale closes the position (ADR 0028 rule 6)")
        else:
            price = request.price
            if price is None:
                price = next((o.stop_price for o in self.desk.open_orders() if o.order_id == order_id), None)
            self.desk.update_stop(order_id, request.target, float(price or 0.0))

    def _send(self, ticker: str, waiting: list[Waiting], sellable: int, working: int) -> None:
        """The stop no longer covers the waiting sales' shares: send them, together no more
        than is held and not already selling."""
        del self.cancelling[ticker]
        self._save()  # off the record before it is sent: a restart never sends it twice
        for entry in waiting:
            shares = min(-int(entry.intent.quantity), sellable)
            if shares <= 0:
                self.desk.resolved(entry, "sent_before_restart" if working > 0 else "nothing_held")
                continue
            order_id = self.desk.send_sale(entry, shares)
            if order_id is None:
                self.desk.resolved(entry, "sale_refused")
                continue
            sellable -= shares
            self.desk.resolved(entry, "sent", order_id)
        self.reconcile(ticker)  # a refused or smaller sale leaves shares the stop must cover

    def _expired(self, waiting: Waiting) -> bool:
        now = self.desk.now()
        if waiting.session != now.date():
            return True
        return self.deadline is not None and (now.hour, now.minute) >= self.deadline

    def _expire(self, ticker: str) -> None:
        waiting = self.cancelling.get(ticker)
        if not waiting:
            return
        expired = [w for w in waiting if self._expired(w)]
        if not expired:
            return
        for entry in expired:
            self.desk.resolved(entry, "cancel_unconfirmed")  # the stop keeps the position
        left = [w for w in waiting if w not in expired]
        if left:
            self.cancelling[ticker] = left
        else:
            del self.cancelling[ticker]
            # Nothing waits on the stop now: what was asked for it is forgotten, and reconcile
            # sets it for the held shares again. A cancel the broker confirms later is met by a
            # new stop, as any cancel is.
            self.requested = {i: r for i, r in self.requested.items() if r.ticker != ticker}
        self._save()

    # ----- persistence: only the waiting sales ----------------------------------------------

    def _load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        raw = self.desk.load()
        if not raw:
            return
        for ticker, entries in (json.loads(raw).get("cancelling") or {}).items():
            self.cancelling[ticker] = [
                Waiting(self.desk.intent_from(e["intent"]), date.fromisoformat(e["session"]), e["trace"])
                for e in entries]

    def _save(self) -> None:
        payload = {"cancelling": {t: [w.to_json() for w in ws] for t, ws in sorted(self.cancelling.items())}}
        self.desk.save(json.dumps(payload, sort_keys=True, default=str))


__all__ = ["DEADLINE", "Desk", "OpenOrder", "Protection", "Request", "Waiting"]
