"""A fake broker and LEAN transaction handler for the live protection tests (#896 redesign).

It keeps two views, as live LEAN does: the broker's orders and positions (the truth the
invariants are checked against), and LEAN's own copy of each open order, which an update
changes as soon as it is asked for (``BrokerageTransactionHandler.HandleUpdateOrderRequest``).
Cancels and updates are only requests until the test confirms them; fills, rejections and the
broker's own cancels arrive as order events through ``OnOrderEvent``.

Like Alpaca it refuses a second change of an order while one is pending (asynchronously: a
failed-update event, or a cancel answered with an error and no event), and with ``acks`` it
leaves new orders unacknowledged (LEAN's status New) until :meth:`ack`, so a refusal can come
after the submission returned.
"""

from __future__ import annotations

import types
from dataclasses import dataclass, replace
from datetime import datetime

from sigmarail_lab.v3.decision import split_shares
from sigmarail_lab.v3.live_protection import BrokerOrder

STOP_TAG = "v3:attach_stop:"


class Sym:
    """A LEAN symbol: hashable, with ``Value``."""

    def __init__(self, ticker):
        self.Value = ticker

    def __repr__(self):
        return f"Sym({self.Value})"


class LeanDefaultBrokerageModel:
    """LEAN's ``DefaultBrokerageModel.ApplySplit``: each open ticket updated from LEAN's copy of
    the order, its quantity divided and its stop price multiplied by the split factor (stops
    only here)."""

    def ApplySplit(self, tickets, split):
        for ticket in tickets:
            ticket.Update(types.SimpleNamespace(Quantity=int(ticket.Quantity / split.SplitFactor),
                                                StopPrice=float(ticket.StopPrice) * split.SplitFactor, Tag=None))


@dataclass
class Held:
    order_id: int
    ticker: str
    quantity: int  # signed, what still rests
    kind: str  # "stop" or the order type
    stop: float | None
    tag: str
    status: str = "open"  # "new" until the broker acknowledges it


class FakeBroker:
    def __init__(self, algorithm, harness, held=None, first_id=100):
        self.algorithm, self.harness = algorithm, harness
        self.positions = dict(held or {})
        self.orders: dict[int, Held] = {}
        self.local: dict[int, types.SimpleNamespace] = {}  # LEAN's copy
        self.filled: dict[int, int] = {}
        self.cancels: list[int] = []  # cancel requests, in order
        self.updates: list[tuple[int, int, float]] = []  # update requests (id, signed remaining qty, stop)
        self.pending_cancel: set[int] = set()
        self.pending_update: dict[int, tuple[int, float]] = {}
        self.pending_tag: dict[int, str] = {}  # the tag a pending update asks for
        self.refuse: set[str] = set()  # order kinds refused at submission
        self.reject_message = ""  # the message a broker rejection carries
        self.cancel_refused: dict[int, str] = {}  # cancels the broker refused: LEAN raises no event
        self.prices: dict[str, float] = {}  # last prices
        self.halts: list[str] = []  # the algorithm's ``Quit`` calls
        self.acks = False  # new orders wait for :meth:`ack`
        self.second_changes = 0  # changes refused because one was pending
        self.asked_at: dict[int, datetime] = {}  # when the pending change of an order was asked
        self.closed: dict[int, str] = {}  # ticker of each closed order
        self.stop_actions: list[tuple[str, str]] = []  # (ticker, "place" | "cancel" | "update") on stops
        self.fill_times: dict[int, datetime] = {}  # each order's last fill
        self.tags_events = False  # events carry the answered request's client id (#900 item 8)
        # Alpaca's own ids: an applied replace closes the order as ``replaced`` and opens a new
        # one (#900 item 9). LEAN keeps one order id; a read follows the chain from its first.
        self.first_broker_id: dict[int, int] = {}
        self.replaced: dict[int, int] = {}  # broker id -> the broker id that replaced it
        self.next_broker_id = 9000
        self.history: dict[str, list] = {}  # ticker -> (time, LEAN's split factor), the data's splits
        self.time: datetime | None = None  # the world's clock, for fills while no process runs
        self.next_id = first_id
        self.symbols = {t: Sym(t) for t in ("AAA", "BBB", "SATS")}
        self._wire()

    # ----- wiring into the stubbed algorithm ----------------------------------------------------

    def _wire(self):
        algorithm, broker = self.algorithm, self
        algorithm._symbols = {t: self.symbols[t] for t in ("AAA", "SATS")}

        class Portfolio:
            Cash, TotalPortfolioValue = 500.0, 1000.0

            def __getitem__(self, symbol):
                quantity = broker.positions.get(symbol.Value, 0)
                return types.SimpleNamespace(Quantity=quantity, AveragePrice=50.0, HoldingsValue=quantity * 50.0,
                                             Symbol=symbol)

            @property
            def Values(self):  # every holding, the strategy's tickers or not
                return [self[broker.symbols[t]] for t in sorted(broker.positions) if broker.positions[t]]

        algorithm.Portfolio = Portfolio()
        hours = types.SimpleNamespace(
            GetNextMarketOpen=lambda t, extended: datetime(t.year, t.month, t.day, 9, 30),
            GetNextMarketClose=lambda t, extended: datetime(t.year, t.month, t.day, 16, 0),
            GetPreviousTradingDay=lambda t: datetime(2025, 6, 3, 0, 0))
        securities = {"SPY": types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours))}
        for symbol in self.symbols.values():
            securities[symbol] = types.SimpleNamespace(Exchange=types.SimpleNamespace(Hours=hours),
                                                       Price=self.prices.get(symbol.Value, 0.0))
        algorithm.Securities = securities
        algorithm.Transactions = types.SimpleNamespace(
            GetOpenOrders=lambda: list(self.local.values()),
            CancelOrder=self._cancel_request,
            GetOrderById=lambda order_id: self.local.get(order_id),
            GetOrderTicket=lambda order_id: types.SimpleNamespace(
                QuantityFilled=self.filled.get(order_id, 0),
                CancelRequest=types.SimpleNamespace(Response=types.SimpleNamespace(
                    IsError=order_id in self.cancel_refused, ErrorMessage=self.cancel_refused.get(order_id, ""))),
                UpdateRequests=[],
                Update=lambda fields, order_id=order_id: self._update_request(order_id, fields)))
        algorithm.MarketOnOpenOrder = lambda symbol, quantity, asynchronous, tag: self._submit(
            symbol, quantity, "moo", None, tag)
        algorithm.StopMarketOrder = lambda symbol, quantity, stop, asynchronous, tag: self._submit(
            symbol, quantity, "stop" if tag.startswith(STOP_TAG) else "stop_day", stop, tag)
        algorithm.MarketOrder = lambda symbol, quantity, asynchronous, tag: self._submit(
            symbol, quantity, "market", None, tag)
        algorithm.MarketOnCloseOrder = lambda symbol, quantity, asynchronous, tag: self._submit(
            symbol, quantity, "moc", None, tag)
        algorithm.LimitOrder = lambda symbol, quantity, limit, asynchronous, tag: self._submit(
            symbol, quantity, "limit_day", None, tag)
        algorithm.Quit = lambda message="": self.halts.append(message)

    def price(self, ticker, value):
        self.prices[ticker] = value
        self.algorithm.Securities[self.symbols[ticker]].Price = value

    def rest(self, order_id, ticker, quantity, stop, tag):
        """An order already resting at the broker, known to this process under ``order_id``."""
        self.orders[order_id] = Held(order_id, ticker, quantity, "stop" if tag.startswith(STOP_TAG) else "moo",
                                     stop, tag)
        self.local[order_id] = types.SimpleNamespace(Id=order_id, Symbol=self.symbols[ticker], Quantity=quantity,
                                                     StopPrice=stop, Tag=tag, Time=self.algorithm.Time)

    def restart(self, algorithm):
        """A new process on the same account: LEAN numbers the broker's open orders afresh, as
        they rest there (a resize the broker hasn't accepted isn't in them), and the cancels and
        updates the last process asked for are still pending at the broker."""
        renumber = {}
        for old in sorted(self.orders):
            self.next_id += 1
            renumber[old] = self.next_id
        self.orders = {renumber[i]: replace(o, order_id=renumber[i]) for i, o in self.orders.items()}
        self.pending_cancel = {renumber[i] for i in self.pending_cancel if i in renumber}
        self.asked_at = {renumber[i]: at for i, at in self.asked_at.items() if i in renumber}
        self.cancel_refused = {renumber[i]: m for i, m in self.cancel_refused.items() if i in renumber}
        self.fill_times = {renumber[i]: t for i, t in self.fill_times.items() if i in renumber}
        self.first_broker_id = {renumber[i]: b for i, b in self.first_broker_id.items() if i in renumber}
        # The new process sees each order from its remaining shares, filled part none.
        self.pending_update = {renumber[i]: (total - self.filled.get(i, 0), stop)
                               for i, (total, stop) in self.pending_update.items() if i in renumber}
        self.pending_tag = {renumber[i]: t for i, t in self.pending_tag.items() if i in renumber}
        self.filled = {}
        self.algorithm = algorithm
        self._wire()
        self.local = {i: types.SimpleNamespace(Id=i, Symbol=self.symbols[o.ticker], Quantity=o.quantity,
                                               StopPrice=o.stop, Tag=o.tag, Time=algorithm.Time)
                      for i, o in self.orders.items()}
        return renumber

    # ----- requests from the algorithm ---------------------------------------------------------

    def _submit(self, symbol, quantity, kind, stop, tag):
        if kind in self.refuse or (kind == "stop" and "stop" in self.refuse):
            response = types.SimpleNamespace(ErrorCode="BrokerageFailedToSubmitOrder", ErrorMessage="refused")
            return types.SimpleNamespace(OrderId=-1, Status=self.harness.OrderStatus.Invalid,
                                         SubmitRequest=types.SimpleNamespace(Response=response))
        self.next_id += 1
        order_id = self.next_id
        if kind == "stop":
            self.stop_actions.append((symbol.Value, "place"))
        self.orders[order_id] = Held(order_id, symbol.Value, int(quantity), kind, stop, tag,
                                     "new" if self.acks else "open")
        self.local[order_id] = types.SimpleNamespace(Id=order_id, Symbol=symbol, Quantity=int(quantity),
                                                     StopPrice=stop, Tag=tag, Time=self.algorithm.Time)
        status = self.harness.OrderStatus.New if self.acks else self.harness.OrderStatus.Submitted
        if self.acks:
            self.local[order_id].Status = status
        return types.SimpleNamespace(OrderId=order_id, Status=status)

    def ack(self, order_id):
        """The broker acknowledges a new order."""
        self.orders[order_id].status = "open"
        if order_id in self.local:
            self.local[order_id].Status = self.harness.OrderStatus.Submitted
        self._event(order_id, self.harness.OrderStatus.Submitted)

    def unacked(self):
        return sorted(i for i, o in self.orders.items() if o.status == "new")

    def _pending(self, order_id):
        return order_id in self.pending_cancel or order_id in self.pending_update

    def _cancel_request(self, order_id, tag=None):
        self.cancels.append(order_id)
        if tag and order_id in self.local:
            self.local[order_id].Tag = tag  # LEAN writes a cancel's tag over the order's
        self.cancel_refused.pop(order_id, None)
        held = self.orders.get(order_id)
        if held is None:
            return
        if held.kind == "stop":
            self.stop_actions.append((held.ticker, "cancel"))
        if held.status == "new":
            self.cancel_refused[order_id] = "LEAN: the order is not acknowledged yet"  # InvalidNewStatus
            return
        if self._pending(order_id):
            self.second_changes += 1
            self.cancel_refused[order_id] = "the order has a change pending"
            return
        self.pending_cancel.add(order_id)
        self.asked_at[order_id] = self.algorithm.Time

    def _update_request(self, order_id, fields):
        # LEAN's quantity is the order's whole, the filled part included.
        filled = self.filled.get(order_id, 0)
        self.updates.append((order_id, int(fields.Quantity) - filled, float(fields.StopPrice)))
        held = self.orders.get(order_id)
        if held is not None:
            self.stop_actions.append((held.ticker, "update"))
        if held is not None and (held.status == "new" or self._pending(order_id)):
            # Alpaca refuses a replace of an order being replaced or cancelled; LEAN reports it
            # as a failed update (its copy keeps the asked-for values, as LEAN's does).
            self.second_changes += held.status != "new"
            self.local[order_id].Quantity = int(fields.Quantity)
            self.local[order_id].StopPrice = float(fields.StopPrice)
            self.local[order_id].Tag = getattr(fields, "Tag", None) or self.local[order_id].Tag
            self._event(order_id, self.harness.OrderStatus.Submitted, message="Brokerage failed to update order",
                        tag=getattr(fields, "Tag", None))
            return
        if order_id in self.local:
            self.asked_at[order_id] = self.algorithm.Time
            # LEAN applies the update to its own copy before the brokerage answers.
            self.local[order_id].Quantity = int(fields.Quantity)
            self.local[order_id].StopPrice = float(fields.StopPrice)
            self.pending_update[order_id] = (int(fields.Quantity), float(fields.StopPrice))
            if getattr(fields, "Tag", None):
                # Alpaca's replace takes a new client order id (#900).
                self.local[order_id].Tag = self.pending_tag[order_id] = fields.Tag

    # ----- the broker answers ----------------------------------------------------------------

    def down(self):
        """The process stops: the broker carries on, and its events reach no one."""
        self.algorithm = None

    def _event(self, order_id, status, fill=0, price=0.0, message="", tag=None):
        if self.algorithm is None:
            return
        held = self.orders.get(order_id)
        ticker = held.ticker if held is not None else self.closed.get(order_id, "AAA")
        self.algorithm.OnOrderEvent(types.SimpleNamespace(
            OrderId=order_id, Symbol=self.symbols[ticker], Status=status, FillQuantity=fill, FillPrice=price,
            Message=message, OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0)),
            ClientOrderId=tag if self.tags_events else None))

    def _close(self, order_id):
        held = self.orders.pop(order_id, None)
        if held is not None:
            self.closed[order_id] = held.ticker  # its last event still names it
        self.local.pop(order_id, None)
        self.pending_cancel.discard(order_id)
        self.pending_update.pop(order_id, None)
        self.pending_tag.pop(order_id, None)

    def confirm_cancel(self, order_id):
        assert order_id in self.pending_cancel, f"no cancel was asked for {order_id}"
        self._close(order_id)
        self._event(order_id, self.harness.OrderStatus.Canceled)

    def broker_cancel(self, order_id):
        """The broker cancels or expires it on its own."""
        self._close(order_id)
        self._event(order_id, self.harness.OrderStatus.Canceled)

    def confirm_update(self, order_id):
        total, stop = self.pending_update.pop(order_id)
        if abs(total) <= abs(self.filled.get(order_id, 0)):
            self._event(order_id, self.harness.OrderStatus.Submitted, message="Brokerage failed to update order",
                        tag=self.pending_tag.pop(order_id, None))
            return
        held = self.orders[order_id]
        held.quantity, held.stop = total - self.filled.get(order_id, 0), stop
        asked_tag = self.pending_tag.pop(order_id, None)
        held.tag = asked_tag or held.tag
        current = self._broker_id(order_id)
        self.next_broker_id += 1
        self.replaced[current] = self.next_broker_id  # Alpaca: the old order is ``replaced``
        if order_id in self.local:  # the brokerage reports the order as the broker holds it (#900)
            self.local[order_id].Quantity = held.quantity + self.filled.get(order_id, 0)
            self.local[order_id].StopPrice, self.local[order_id].Tag = stop, held.tag
        self._event(order_id, self.harness.OrderStatus.UpdateSubmitted, tag=asked_tag)

    def fail_update(self, order_id):
        """The brokerage refuses the update: LEAN's copy keeps the asked-for values (as LEAN does)."""
        self.pending_update.pop(order_id)
        self._event(order_id, self.harness.OrderStatus.Submitted, message="Brokerage failed to update order",
                    tag=self.pending_tag.pop(order_id, None))

    def refuse_cancel(self, order_id, message="order is not cancelable"):
        """The broker refuses the cancel: LEAN answers the request with an error, and no event."""
        self.pending_cancel.discard(order_id)
        self.cancel_refused[order_id] = message

    def reject(self, order_id, message=None):
        self._close(order_id)
        self._event(order_id, self.harness.OrderStatus.Invalid, message=self.reject_message if message is None else message)

    def fill(self, order_id, quantity=None, price=45.0):
        """Fill ``quantity`` shares (unsigned; all that rests by default), within what is held."""
        held = self.orders[order_id]
        size = abs(held.quantity) if quantity is None else quantity
        signed = size if held.quantity > 0 else -size
        if signed < 0:
            signed = -min(size, self.positions.get(held.ticker, 0))
            if signed == 0:
                return  # nothing to sell: a real broker refuses a short; left resting
        held.quantity -= signed
        self.filled[order_id] = self.filled.get(order_id, 0) + signed
        at = self.algorithm.Time if self.algorithm is not None else self.time
        if at is not None:
            self.fill_times[order_id] = at
        refused = order_id in self.pending_update and abs(self.pending_update[order_id][0]) <= abs(self.filled[order_id])
        refused_tag = None
        if refused:
            del self.pending_update[order_id]  # a resize below what has filled: the broker refuses it
            refused_tag = self.pending_tag.pop(order_id, None)
        self.positions[held.ticker] = self.positions.get(held.ticker, 0) + signed
        done = held.quantity == 0
        if done:
            self._close(order_id)
        status = self.harness.OrderStatus.Filled if done else self.harness.OrderStatus.PartiallyFilled
        self._event(order_id, status, fill=signed, price=price)
        if refused and not done:
            self._event(order_id, self.harness.OrderStatus.PartiallyFilled, message="Brokerage failed to update order",
                        tag=refused_tag)

    # ----- what the broker holds ----------------------------------------------------------------

    def _broker_id(self, order_id):
        broker_id = self.first_broker_id.setdefault(order_id, 1000 + order_id)
        while broker_id in self.replaced:
            broker_id = self.replaced[broker_id]
        return broker_id

    def read(self, order_id, follow=True):
        """The order as the broker holds it (#900 item 5): the desk's ``read_order``. It follows
        a replace to the order that replaced it (#900 item 9); unfollowed, a replaced order
        reads as gone, as Alpaca's old id does."""
        held = self.orders.get(order_id)
        first = self.first_broker_id.setdefault(order_id, 1000 + order_id)
        if held is None or (not follow and first in self.replaced):
            return BrokerOrder(False, "", 0, None, self.fill_times.get(order_id))
        return BrokerOrder(True, held.tag, held.quantity, held.stop, self.fill_times.get(order_id))

    def split(self, ticker, ratio):
        """A split of ``ratio`` new shares per old at the start of today, as LEAN live meets it.
        The broker holds its shares and open orders in new shares (#900 item 10), and LEAN's data
        has the split. With a process running, LEAN then calls its brokerage model's
        ``ApplySplit`` with its open tickets (``AlgorithmManager``), whose copies of the orders
        it doesn't rescale itself; then the slice reaches the algorithm. A process started later
        reads it from LEAN's split history."""
        # Its time: now, to a running process (LEAN emits it to a process that saw its warning);
        # the start of today while none runs.
        now = self.algorithm.Time if self.algorithm is not None else self.time
        at = now if self.algorithm is not None else datetime(now.year, now.month, now.day)
        self.history.setdefault(ticker, []).append((at, 1.0 / ratio))
        # A fraction of a share is paid in cash (cash in lieu): every size rounds toward zero.
        self.positions[ticker] = split_shares(self.positions.get(ticker, 0), ratio)
        for order_id, held in self.orders.items():
            if held.ticker != ticker:
                continue
            # Its remaining and its filled shares each rounded down (#900 item 10).
            filled = self.filled.get(order_id, 0)
            held.quantity = split_shares(held.quantity, ratio)
            held.stop = None if held.stop is None else held.stop / ratio
            self.filled[order_id] = split_shares(filled, ratio)
            if order_id in self.pending_update:
                total, stop = self.pending_update[order_id]
                self.pending_update[order_id] = (self.filled[order_id] + split_shares(total - filled, ratio), stop / ratio)
        if self.algorithm is None:
            return
        model = getattr(self.algorithm, "BrokerageModel", None) or LeanDefaultBrokerageModel()
        tickets = [types.SimpleNamespace(OrderId=i, Quantity=self.local[i].Quantity, StopPrice=self.local[i].StopPrice,
                                         Update=lambda fields, i=i: self._update_request(i, fields))
                   for i, held in sorted(self.orders.items())
                   if held.ticker == ticker and held.kind == "stop" and i in self.local]
        model.ApplySplit(tickets, types.SimpleNamespace(SplitFactor=1.0 / ratio))
        self.algorithm._on_split(ticker, 1.0 / ratio, at)

    def split_history(self, symbol, start, end):
        """LEAN's split history for ``symbol`` (its data's, whichever process saw them)."""
        ticker = next(t for t, s in self.symbols.items() if s == symbol)
        occurred = self.harness.SplitType.SplitOccurred
        return [types.SimpleNamespace(Time=at, Type=occurred, SplitFactor=factor)
                for at, factor in self.history.get(ticker, ()) if start <= at < end]

    def answer_old(self, now, older_than, rng):
        """The broker answers every change asked for longer ago than ``older_than``: confirms
        it, or (an update) refuses it. A broker always answers; only a lost answer never comes."""
        for order_id in sorted(self.pending_cancel):
            if now - self.asked_at.get(order_id, now) >= older_than:
                self.confirm_cancel(order_id)
        for order_id in sorted(self.pending_update):
            if order_id in self.pending_update and now - self.asked_at.get(order_id, now) >= older_than:
                self.confirm_update(order_id) if rng.random() < 0.8 else self.fail_update(order_id)
        for order_id in self.unacked():
            if order_id in self.orders and now - self.local[order_id].Time >= older_than:
                self.ack(order_id)

    def stops(self, ticker="AAA"):
        """The broker's resting stops of ``ticker``: [(order id, shares, price)]."""
        return [(o.order_id, -o.quantity, o.stop) for o in self.orders.values()
                if o.ticker == ticker and o.kind == "stop"]

    def _bounds(self, ticker):
        """The shares the stops guard, at least and at most: an update the broker hasn't
        answered may yet be accepted or refused."""
        low = high = 0
        for order_id, shares, _ in self.stops(ticker):
            asked = (-(self.pending_update[order_id][0] - self.filled.get(order_id, 0))
                     if order_id in self.pending_update else shares)
            low, high = low + min(shares, asked), high + max(shares, asked)
        return low, high

    def sales(self, ticker="AAA"):
        return [(o.order_id, -o.quantity, o.kind) for o in self.orders.values()
                if o.ticker == ticker and o.kind != "stop" and o.quantity < 0]

    def check(self, ticker="AAA", priced=True):
        """Both invariants for ``ticker``: no oversell, and (when its stop price is known) every
        held share covered by a stop or a sale, unless a cancel or resize is still pending."""
        held = self.positions.get(ticker, 0)
        low, high = self._bounds(ticker)
        selling = sum(s for _, s, _ in self.sales(ticker))
        assert high + selling <= held, f"{ticker}: up to {high} stop + {selling} selling > {held} held"
        if priced and held > 0:
            # An upsize in flight counts: the protection has asked for all it can.
            upsized = high if any(o in self.pending_update for o, _, _ in self.stops(ticker)) else low
            assert upsized + selling >= held, f"{ticker}: {held} held, {upsized} stop + {selling} selling"
