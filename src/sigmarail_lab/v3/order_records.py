"""What an order record says: one definition each, for the engine and the saved account (#1650).

A record is the engine's own dict for one order (``lean_algorithm._new_order_record``). Its shares
are today's: a split rescales them, so a count alone doesn't say whether the order ever filled.

This module imports nothing from LEAN.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sigmarail_lab.v3.decision import PENDING_STATUSES

#: The order type of a protective stop, which is position state and not an order a decision waits on.
PROTECTIVE_STOP = "protective_stop"


def is_open(record: Mapping[str, Any]) -> bool:
    """Whether the order still works at the broker."""
    return record.get("status") in PENDING_STATUSES


def is_stop(record: Mapping[str, Any]) -> bool:
    """Whether the order is a protective stop."""
    return record.get("order_type") == PROTECTIVE_STOP


def has_filled(record: Mapping[str, Any]) -> bool:
    """Whether the order filled, wholly or in part: a reverse split can round its filled
    shares to none in today's shares, as the broker counts them (#896)."""
    return bool(record.get("fill_quantity") or record.get("filled_before_split"))


def last_filled_on(record: Mapping[str, Any]) -> str:
    """The New York date of the order's last fill, as text; empty when it has none."""
    return max((str(e["time"]) for e in record["events"] if e["fill_quantity"]), default="")[:10]


def expired_line(record: Mapping[str, Any]) -> dict[str, Any]:
    """The session index's line for an order that expired, with its last event: the cancel."""
    return {"kind": "expired", "session": record["submitted_for"], "order_id": record["order_id"],
            "symbol": record["symbol"], "order_type": record["order_type"], "quantity": record["quantity"],
            **record["events"][-1], **({"unfilled": record["unfilled"]} if "unfilled" in record else {})}


__all__ = ["PROTECTIVE_STOP", "expired_line", "has_filled", "is_open", "is_stop", "last_filled_on"]
