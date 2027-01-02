"""The engine's order records, and what a session asks of them without reading every order (#1669).

A run keeps every order it ever placed. A session needs only the orders still open, the last order
of each ticker, and the orders of its own day, so the log keeps those answers and brings them up to
date from the orders that can have changed since: the open ones, and any read by its id since, since
a record is a plain dict that its reader may change.

That rule needs one thread, as in a backtest. Live and on paper an order's event can come on
another thread while the log is read, so there every answer reads every order (``rescan``).

This module imports nothing from LEAN.
"""

from __future__ import annotations

from collections.abc import Iterator, MutableMapping
from datetime import date
from typing import Any

from sigmarail_lab.v3.decision import OrderState
from sigmarail_lab.v3.order_records import is_open, is_stop

Record = dict[str, Any]


def rejected_on(record: Record) -> date | None:
    """The session a rejected order was rejected in: its last event's, or, refused at
    submission with no event, the session it was decided for (ADR 0096 rule 3 amendment)."""
    if record["status"] != "rejected":
        return None
    times = [e["time"] for e in record["events"] if e.get("time")]
    return date.fromisoformat(times[-1][:10]) if times else date.fromisoformat(record["submitted_for"])


def order_state(record: Record) -> OrderState:
    """What a decision sees of an order."""
    return OrderState(
        order_id=record["order_id"],
        symbol=record["symbol"],
        quantity=record["quantity"],
        order_type=record["order_type"],
        status=record["status"],
        submitted_for=date.fromisoformat(record["submitted_for"]),
        message=next((e["message"] for e in reversed(record["events"]) if e["message"]), ""),
        rejected_on=rejected_on(record),
    )


class OrderLog(MutableMapping[int, Record]):
    """Order id -> record, in the order the orders were first recorded.

    An order LEAN refused at submission has a negative id, so that order is not the ids' own.
    ``values()`` and ``items()`` read the records without marking them: change a closed record
    only after reading it by its id.
    """

    def __init__(self, records: dict[int, Record] | None = None, *, rescan: bool = False):
        self._records = {} if records is None else records
        self._rescan = rescan
        self._clear()

    def _clear(self) -> None:
        # order id -> its place in the order of first recording
        self._place = {order_id: place for place, order_id in enumerate(self._records)}
        self._changed: set[int] = set(self._records)
        self._open: set[int] = set()
        self._states: dict[int, OrderState | None] = {}  # None for a protective stop
        self._last: dict[str, int] = {}
        self._days: dict[int, set[str]] = {}
        self._by_day: dict[str, set[int]] = {}

    # -- the mapping --------------------------------------------------------------

    def __getitem__(self, order_id: int) -> Record:
        record = self._records[order_id]
        self._changed.add(order_id)
        return record

    def __setitem__(self, order_id: int, record: Record) -> None:
        self._records[order_id] = record
        self._place.setdefault(order_id, len(self._place))
        self._changed.add(order_id)

    def __delitem__(self, order_id: int) -> None:
        del self._records[order_id]
        self._clear()

    def __contains__(self, order_id: object) -> bool:
        return order_id in self._records

    def __iter__(self) -> Iterator[int]:
        return iter(self._records)

    def __len__(self) -> int:
        return len(self._records)

    def values(self):
        return self._records.values()

    def items(self):
        return self._records.items()

    # -- what a session asks ------------------------------------------------------

    def open_records(self) -> list[Record]:
        """The records of the orders still open, protective stops included."""
        if self._rescan:
            return [r for r in list(self._records.values()) if is_open(r)]
        return [r for i in self._in_order(self._open | self._changed) if is_open(r := self._records[i])]

    def pending(self) -> list[OrderState]:
        """The open orders a decision waits on: a protective stop is position state (ADR 0028 rule 3)."""
        if self._rescan:
            return self._afresh().pending()
        self._refresh()
        return [state for i in self._in_order(self._open) if (state := self._states[i]) is not None]

    def last_by_symbol(self) -> dict[str, OrderState]:
        """Each ticker's last order that is not a protective stop, by the ticker's first order."""
        if self._rescan:
            return self._afresh().last_by_symbol()
        self._refresh()
        return {symbol: self._states[order_id] for symbol, order_id in self._last.items()}

    def of_day(self, day: str) -> list[Record]:
        """The records decided for ``day`` or with an event on it, by order id."""
        if self._rescan:
            return self._afresh().of_day(day)
        self._refresh()
        return [self._records[i] for i in sorted(self._by_day.get(day, ()))]

    # -- keeping the answers ------------------------------------------------------

    def _in_order(self, ids: set[int]) -> list[int]:
        return sorted(ids, key=self._place.__getitem__)

    def _afresh(self) -> OrderLog:
        """A log of its own over the same records: in a live run the broker's thread and the
        algorithm's both ask, so neither may rebuild answers the other is reading."""
        return OrderLog(dict(self._records))

    def _refresh(self) -> None:
        ids = self._in_order(self._open | self._changed)
        self._changed = set()
        for order_id in ids:
            if not self._read(order_id):
                # The record became another ticker's, or a stop: the order before it is now the
                # ticker's last, so every record is read again.
                self._clear()
                return self._refresh_all()

    def _refresh_all(self) -> None:
        ids, self._changed = self._in_order(self._changed), set()
        for order_id in ids:
            self._read(order_id)

    def _read(self, order_id: int) -> bool:
        """Bring the answers up to date with one record; False when that needs them all."""
        record = self._records[order_id]
        state = None if is_stop(record) else order_state(record)
        if order_id in self._states:
            before = self._states[order_id]
            if (before and before.symbol) != (state and state.symbol):
                return False
        self._states[order_id] = state
        (self._open.add if is_open(record) else self._open.discard)(order_id)
        if state is not None:
            last = self._last.setdefault(state.symbol, order_id)
            if self._place[last] < self._place[order_id]:
                self._last[state.symbol] = order_id
        days = {record["submitted_for"], *(e["time"][:10] for e in record["events"])}
        for day in self._days.get(order_id, set()) - days:
            self._by_day[day].discard(order_id)
        for day in days:
            self._by_day.setdefault(day, set()).add(order_id)
        self._days[order_id] = days
        return True


__all__ = ["OrderLog", "order_state", "rejected_on"]
