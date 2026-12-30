"""What an order record says: one definition each, for the engine and the saved account (#1650).

A record is the engine's own dict for one order (``lean_algorithm._new_order_record``). Its shares
are today's: a split rescales them, so a count alone doesn't say whether the order ever filled.

This module imports nothing from LEAN.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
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


#: The kinds of line in the sessions index that are results: each carries ``seq`` (ADR 0161).
RESULT_KINDS = frozenset({"close", "order", "fill", "expired", "dividend", "split"})


def order_line(record: Mapping[str, Any], kind: str = "order", broker_ids: Iterable[str] = ()) -> dict[str, Any]:
    """The sessions index's line for an order's last event (ADR 0161): ``order`` for a status
    change that is no fill, ``fill``, or ``expired``. ``order_ref`` is the number of the order's
    first line; ``BrokerId`` is LEAN's list of the brokerage's ids for it, empty with no brokerage."""
    return {"kind": kind, "order_ref": record.get("order_ref"), "session": record["submitted_for"],
            "order_id": record["order_id"], "symbol": record["symbol"], "order_type": record["order_type"],
            "quantity": record["quantity"], "tag": record.get("tag"), "setup": record.get("setup"),
            "BrokerId": [str(i) for i in broker_ids], **record["events"][-1]}


def expired_line(record: Mapping[str, Any], broker_ids: Iterable[str] = ()) -> dict[str, Any]:
    """The session index's line for an order that expired, with its last event: the cancel."""
    return {**order_line(record, "expired", broker_ids),
            **({"unfilled": record["unfilled"]} if "unfilled" in record else {})}


def unsaved_results(lines: Iterable[Mapping[str, Any]], saved_seq: int) -> tuple[list[int], int]:
    """The numbers of the result lines a saved account doesn't reflect and that no ``void`` line
    names yet, and the highest number any line has (ADR 0161 rule 5)."""
    lines = list(lines)
    voided = {line.get("voids") for line in lines if line.get("kind") == "void"}
    numbers = [line["seq"] for line in lines if line.get("kind") in RESULT_KINDS and isinstance(line.get("seq"), int)]
    return sorted({n for n in numbers if n > saved_seq and n not in voided}), max([saved_seq, *numbers])


def closed_sessions(lines: Iterable[Mapping[str, Any]]) -> set[str]:
    """The sessions with a ``close`` line no ``void`` line names."""
    lines = list(lines)
    voided = {line.get("voids") for line in lines if line.get("kind") == "void"}
    return {line["session"] for line in lines if line.get("kind") == "close" and line.get("seq") not in voided}


__all__ = ["PROTECTIVE_STOP", "RESULT_KINDS", "closed_sessions", "expired_line", "has_filled", "is_open", "is_stop",
           "last_filled_on", "order_line", "unsaved_results"]
