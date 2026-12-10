"""The v3 runtime's state as JSON, so a live deployment keeps it across restarts (#224).

ADR 0012: live state is persisted per deployment after each decision and fill. On restart
the broker is authoritative for positions and open orders, and the fields only the strategy
knows are restored from the persisted state: entry prices and dates, setups, stops, highs
and lows, ADR 0044's entries, ADR 0092's trims and entry sizes, ADR 0091's open trades,
results, streak and anchoring equities, cooldowns, exit history, the equity peak and pause, the
``once`` rules that fired, live insights, the regime's confirmation counts and the fills no
decision has counted yet (#804).

:func:`book_to_json` and :func:`book_from_json` round-trip a :class:`StateBook` exactly;
``StrategyRuntime.snapshot`` and ``restore`` add the runtime's own state around it.
"""

from __future__ import annotations

from dataclasses import asdict, fields
from datetime import date
from typing import Any

from sigmarail_lab.v3.state import OrderState, Position, StateBook, SymbolState

STATE_KIND = "sigmarail.v3_runtime_state"
STATE_VERSION = 1


class ReconciliationError(RuntimeError):
    """The persisted state and the broker disagree in a way no recorded order explains.

    ADR 0012: the deployment halts instead of guessing.
    """


def _date(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def _iso(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _position_json(pos: Position) -> dict[str, Any]:
    out = asdict(pos)
    out["entry_date"] = _iso(pos.entry_date)
    return out


def _position_from(data: dict[str, Any]) -> Position:
    known = {f.name for f in fields(Position)}
    values = {k: v for k, v in data.items() if k in known}
    values["entry_date"] = _date(values.get("entry_date"))
    return Position(**values)


def book_to_json(book: StateBook) -> dict[str, Any]:
    """Every field of ``book``, as JSON values."""
    return {
        "cash": book.cash,
        "session": book.session,
        "session_date": _iso(book.session_date),
        "positions": {s: _position_json(p) for s, p in sorted(book.positions.items())},
        "orders": {s: asdict(o) for s, o in sorted(book.orders.items())},
        "symbols": {s: asdict(o) for s, o in sorted(book.symbols.items())},
        "last_prices": dict(sorted(book.last_prices.items())),
        "last_price_session": dict(sorted(book.last_price_session.items())),
        "priced": sorted(book.priced),
        "decision_date": _iso(book.decision_date),
        "peak_equity": book.peak_equity,
        "paused_until": _iso(book.paused_until),
        # ADR 0091.
        "decision_equity": book.decision_equity,
        "prior_decision_equity": book.prior_decision_equity,
        "week_start": _iso(book.week_start),
        "week_anchor_equity": book.week_anchor_equity,
        "loss_streak": book.loss_streak,
    }


def book_from_json(data: dict[str, Any]) -> StateBook:
    """The :class:`StateBook` that :func:`book_to_json` described."""
    order_fields = {f.name for f in fields(OrderState)}
    symbol_fields = {f.name for f in fields(SymbolState)}
    return StateBook(
        cash=float(data["cash"]),
        session=int(data["session"]),
        session_date=_date(data.get("session_date")),
        positions={s: _position_from(p) for s, p in data.get("positions", {}).items()},
        orders={s: OrderState(**{k: v for k, v in o.items() if k in order_fields})
                for s, o in data.get("orders", {}).items()},
        symbols={s: SymbolState(**{k: v for k, v in o.items() if k in symbol_fields})
                 for s, o in data.get("symbols", {}).items()},
        last_prices={s: float(v) for s, v in data.get("last_prices", {}).items()},
        last_price_session={s: int(v) for s, v in data.get("last_price_session", {}).items()},
        priced=set(data.get("priced", [])),
        decision_date=_date(data.get("decision_date")),
        peak_equity=data.get("peak_equity"),
        paused_until=_date(data.get("paused_until")),
        decision_equity=data.get("decision_equity"),
        prior_decision_equity=data.get("prior_decision_equity"),
        week_start=_date(data.get("week_start")),
        week_anchor_equity=data.get("week_anchor_equity"),
        loss_streak=None if data.get("loss_streak", 0) is None else int(data.get("loss_streak", 0)),
    )


__all__ = ["STATE_KIND", "STATE_VERSION", "ReconciliationError", "book_from_json", "book_to_json"]
