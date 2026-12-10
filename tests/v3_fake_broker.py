"""A fake broker and LEAN transaction handler for the live protection tests (#896 redesign).

It keeps two views, as live LEAN does: the broker's orders and positions (the truth the
invariants are checked against), and LEAN's own copy of each open order, which an update
changes as soon as it is asked for (``BrokerageTransactionHandler.HandleUpdateOrderRequest``).
Cancels and updates are only requests until the test confirms them; fills, rejections and the
broker's own cancels arrive as order events through ``OnOrderEvent``.
"""

from __future__ import annotations

import types
from dataclasses import dataclass, replace
from datetime import datetime

STOP_TAG = "v3:attach_stop:"


class Sym:
    """A LEAN symbol: hashable, with ``Value``."""

    def __init__(self, ticker):
        self.Value = ticker

    def __repr__(self):
        return f"Sym({self.Value})"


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
        self.refuse: set[str] = set()  # order kinds refused at submission
        self.reject_message = ""  # the message a broker rejection carries
        self.cancel_refused: dict[int, str] = {}  # cancels the broker refused: LEAN raises no event
        self.prices: dict[str, float] = {}  # last prices
        self.halts: list[str] = []  # the algorithm's ``Quit`` calls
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
                return types.SimpleNamespace(Quantity=quantity, AveragePrice=50.0, HoldingsValue=quantity * 50.0)

        algorithm.Portfolio = Portfolio()
        hours = types.SimpleNamespace(
            GetNextMarketOpen=lambda t, extended: datetime(t.year, t.month, t.day, 9, 30),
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
        # The new process sees each order from its remaining shares, filled part none.
        self.pending_update = {renumber[i]: (total - self.filled.get(i, 0), stop)
                               for i, (total, stop) in self.pending_update.items() if i in renumber}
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
        self.orders[order_id] = Held(order_id, symbol.Value, int(quantity), kind, stop, tag)
        self.local[order_id] = types.SimpleNamespace(Id=order_id, Symbol=symbol, Quantity=int(quantity),
                                                     StopPrice=stop, Tag=tag, Time=self.algorithm.Time)
        return types.SimpleNamespace(OrderId=order_id, Status=self.harness.OrderStatus.Submitted)

    def _cancel_request(self, order_id, tag=""):
        self.cancels.append(order_id)
        self.cancel_refused.pop(order_id, None)
        if order_id in self.orders:
            self.pending_cancel.add(order_id)

    def _update_request(self, order_id, fields):
        # LEAN's quantity is the order's whole, the filled part included.
        filled = self.filled.get(order_id, 0)
        self.updates.append((order_id, int(fields.Quantity) - filled, float(fields.StopPrice)))
        if order_id in self.local:
            # LEAN applies the update to its own copy before the brokerage answers.
            self.local[order_id].Quantity = int(fields.Quantity)
            self.local[order_id].StopPrice = float(fields.StopPrice)
            self.pending_update[order_id] = (int(fields.Quantity), float(fields.StopPrice))

    # ----- the broker answers ----------------------------------------------------------------

    def down(self):
        """The process stops: the broker carries on, and its events reach no one."""
        self.algorithm = None

    def _event(self, order_id, status, fill=0, price=0.0, message=""):
        if self.algorithm is None:
            return
        held = self.orders.get(order_id)
        ticker = held.ticker if held is not None else "AAA"
        self.algorithm.OnOrderEvent(types.SimpleNamespace(
            OrderId=order_id, Symbol=self.symbols[ticker], Status=status, FillQuantity=fill, FillPrice=price,
            Message=message, OrderFee=types.SimpleNamespace(Value=types.SimpleNamespace(Amount=0.0))))

    def _close(self, order_id):
        self.orders.pop(order_id, None)
        self.local.pop(order_id, None)
        self.pending_cancel.discard(order_id)
        self.pending_update.pop(order_id, None)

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
            self._event(order_id, self.harness.OrderStatus.Submitted, message="Brokerage failed to update order")
            return
        held = self.orders[order_id]
        held.quantity, held.stop = total - self.filled.get(order_id, 0), stop
        self._event(order_id, self.harness.OrderStatus.UpdateSubmitted)

    def fail_update(self, order_id):
        """The brokerage refuses the update: LEAN's copy keeps the asked-for values (as LEAN does)."""
        self.pending_update.pop(order_id)
        self._event(order_id, self.harness.OrderStatus.Submitted, message="Brokerage failed to update order")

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
        refused = order_id in self.pending_update and abs(self.pending_update[order_id][0]) <= abs(self.filled[order_id])
        if refused:
            del self.pending_update[order_id]  # a resize below what has filled: the broker refuses it
        self.positions[held.ticker] = self.positions.get(held.ticker, 0) + signed
        done = held.quantity == 0
        if done:
            self._close(order_id)
        status = self.harness.OrderStatus.Filled if done else self.harness.OrderStatus.PartiallyFilled
        self._event(order_id, status, fill=signed, price=price)
        if refused and not done:
            self._event(order_id, self.harness.OrderStatus.PartiallyFilled, message="Brokerage failed to update order")

    # ----- what the broker holds ----------------------------------------------------------------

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
