"""A backtest's results as rows: built from its stored record, checked, then loaded (ADR 0162).

:func:`project` turns a run's session record (``v3_sessions``) and LEAN's own closed trades into
the rows of four tables; :func:`check` rebuilds the record's shares and cash from those rows and
compares LEAN's totals; :func:`load_run` writes one run and its marker. The tables are defined in
``sql/operations/run_results.sql``.

The Lead runs the load from the work folder, for runs named one by one (ADR 0133)::

    python -m sigmarail.features.run_results --run RUN_ID [--run RUN_ID ...] [--plan | --dry-run] [--reload]

- ``--plan`` writes nothing and never reads ``artifact_json``: per run, loaded, stale or not loaded.
- ``--dry-run`` writes nothing: it reads each record, builds the rows and runs the checks.
- Without either, each run is loaded in the order given, one at a time. A run whose marker is
  current is skipped unless ``--reload``. The exit status is 1 when any run failed.

The stored record stays the source: a run with no current marker is answered from its record.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time as clock
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sigmarail_lab.v3.session_record_file import LISTS, RecordFile, is_record_file

from ..artifact_codec import ArtifactCodecError
from ..artifact_codec import decode as decode_artifact
from ..sql_script import split_sql_statements

#: Raised when the rows :func:`project` builds from the same record would differ.
PROJECTOR_VERSION = 1
#: The three tables that share one row number, then the trades.
NUMBERED = ("run_order_event", "run_cash_event", "run_close")
TABLES = (*NUMBERED, "run_trade")
MARKER = "run_result_load"
SCHEMA_FILE = (
    Path(__file__).resolve().parents[1] / "sql" / "operations" / "run_results.sql"
)

COLUMNS: dict[str, tuple[str, ...]] = {
    "run_order_event": (
        "run_id",
        "seq",
        "order_ref",
        "time",
        "session",
        "submitted_for",
        "ticker",
        "order_type",
        "status",
        "expired",
        "quantity",
        "fill_quantity",
        "fill_price",
        "fee",
        "slippage",
        "setup",
        "tag",
        "BrokerId",
    ),
    "run_cash_event": (
        "run_id",
        "seq",
        "session",
        "ticker",
        "type",
        "amount",
        "split_factor",
        "quantity_after",
    ),
    "run_close": (
        "run_id",
        "session",
        "seq",
        "equity",
        "cash",
        "benchmark_closeunadj",
        "benchmark_distribution",
        "benchmark_split_factor",
    ),
    "run_trade": (
        "run_id",
        "trade_index",
        "ticker",
        "quantity",
        "entryPrice",
        "exitPrice",
        "profitLoss",
        "totalFees",
        "entry_session",
        "exit_session",
        "entry_seq",
        "exit_seq",
        "setup",
    ),
    MARKER: (
        "run_id",
        "projector_version",
        "rows",
        "trades",
        "sessions_cash_unchecked",
        "record_created_at",
        "record_sha256",
    ),
}

#: Every read: two threads and under the server's per-query memory.
READ = {"max_threads": 2, "max_memory_usage": 700_000_000}
#: Every delete is finished before the next statement.
DELETE = {"mutations_sync": 2, "lightweight_deletes_sync": 2}
#: The record's lists no row is built from: most of its bytes, never kept in memory.
_UNREAD = frozenset({"decisions", "slot_records"})
_NEW_YORK = ZoneInfo("America/New_York")
_CENT = 0.01
_DECODER = json.JSONDecoder()
_GAP = " \t\r\n,:"

Rows = dict[str, list[dict[str, Any]]]


# ---------------------------------------------------------------------------------------------
# The projector: no client, no clock.


def _number(value: Any) -> float | None:
    """A finite number, or None for anything else: unknown stays unknown."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _shares(value: Any) -> int | None:
    """A whole number of shares, or None."""
    number = _number(value)
    return int(number) if number is not None and number == int(number) else None


def _order_name(order: Mapping[str, Any], place: int) -> str:
    """How a refusal names an order: its own id, or its place in the record when it has none."""
    order_id = order.get("order_id")
    return f"order {order_id}" if order_id is not None else f"order number {place + 1}"


def _known(
    value: Any, field: str, order: Mapping[str, Any], place: int, at: Any = None
) -> Any:
    """The value, or a refusal that names the order: an unknown is never stored as a filled value."""
    if value is None or value == "":
        where = (
            f"{_order_name(order, place)}'s event at {at}"
            if at is not None
            else _order_name(order, place)
        )
        raise ValueError(f"{where} has no readable {field}")
    return value


def _day(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def _new_york_day(utc_text: Any) -> date:
    """The New York date of one of LEAN's UTC times (``2010-01-04T21:00:00Z``)."""
    moment = datetime.fromisoformat(str(utc_text).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_NEW_YORK).date()


def _price_key(price: float) -> int:
    return round(price * 1_000_000)


def project(
    record: Mapping[str, Any], lean_result: Mapping[str, Any], run_id: str = ""
) -> Rows:
    """The run's rows, by table, from its session record and LEAN's ``totalPerformance``.

    Numbering is fixed: by session; within one, order events timed at midnight (LEAN's own, such
    as a delisting's sale, which the record's cash already holds when its first cash event is
    applied), then its cash events in the record's order, then the other order events by (time,
    order id, the event's place in its order), then the close.
    """
    sessions = [
        s
        for s in record.get("sessions") or []
        if isinstance(s, dict) and s.get("session")
    ]
    orders = [o for o in record.get("orders") or [] if isinstance(o, dict)]
    actions = [
        a
        for a in record.get("corporate_actions") or []
        if isinstance(a, dict) and a.get("session")
    ]
    splits: dict[str, list[str]] = {}
    for action in actions:
        if action.get("type") == "split":
            splits.setdefault(str(action.get("symbol")), []).append(
                str(action["session"])[:10]
            )

    # (session, kind, ...) sorts every row into its place: -1 a midnight order event, 0 cash,
    # 1 any other order event, 2 the close.
    keyed: list[tuple[tuple, str, Any]] = []
    for place, action in enumerate(actions):
        keyed.append(((str(action["session"])[:10], 0, place), "cash", action))
    for index, order in enumerate(orders):
        for place, event in enumerate(order.get("events") or []):
            moment = str(
                event.get("time")
                or event.get("processed_at")
                or order.get("submitted_for")
            )
            order_id = (
                order.get("order_id") if isinstance(order.get("order_id"), int) else 0
            )
            kind = -1 if moment[11:19] in ("", "00:00:00") else 1
            keyed.append(
                (
                    (moment[:10], kind, moment, order_id, index, place),
                    "order",
                    (index, place, moment, event),
                )
            )
    for session in sessions:
        keyed.append(((str(session["session"])[:10], 2), "close", session))
    keyed.sort(key=lambda item: item[0])

    benchmark = (
        record.get("benchmark") if isinstance(record.get("benchmark"), dict) else {}
    )
    raw_basis = benchmark.get("price_basis") == "raw"
    closes = {
        str(c.get("session"))[:10]: c.get("close")
        for c in benchmark.get("closes") or []
        if isinstance(c, dict)
    }
    paid: dict[str, float] = {}
    split_by: dict[str, float] = {}
    for action in benchmark.get("corporate_actions") or []:
        day = str(action.get("session"))[:10]
        if (
            action.get("type") == "dividend"
            and _number(action.get("distribution")) is not None
        ):
            paid[day] = paid.get(day, 0.0) + float(action["distribution"])
        elif (
            action.get("type") == "split"
            and _number(action.get("split_factor")) is not None
        ):
            split_by[day] = split_by.get(day, 1.0) * float(action["split_factor"])

    rows: Rows = {table: [] for table in TABLES}
    first_seq: dict[int, int] = {}
    last_day = {
        i: max(
            (str(e.get("time") or "")[:10] for e in o.get("events") or []), default=""
        )
        for i, o in enumerate(orders)
    }
    first_day = {
        i: min(
            (str(e.get("time") or "")[:10] for e in o.get("events") or []), default=""
        )
        for i, o in enumerate(orders)
    }
    # The cash just before the next cash event: the starting cash, then each close's, less what
    # the fills since then cost.
    cash_before = (
        _number((record.get("run_spec") or {}).get("cash"))
        if isinstance(record.get("run_spec"), dict)
        else None
    )
    fills: dict[tuple[str, date, int, int], tuple[int, Any]] = {}
    by_day: dict[str, list[Mapping[str, Any]]] = {}
    for action in actions:
        by_day.setdefault(str(action["session"])[:10], []).append(action)
    amounts: dict[str, list[tuple[bool, float | None]]] = {}
    held: dict[str, int] = {}
    seq = 0
    for _, kind, item in keyed:
        if kind == "cash":
            day = str(item["session"])[:10]
            if day not in amounts:
                amounts[day] = _session_amounts(by_day[day], cash_before, held)
                cash_before = _number(by_day[day][-1].get("cash_after"))
            kept, amount = amounts[day].pop(0)
            if not kept:
                continue  # no shares held at the event: nothing changed
            quantity_after = _shares(item.get("quantity_after"))
            if item["type"] == "split":
                held[str(item.get("symbol"))] = quantity_after
            seq += 1
            rows["run_cash_event"].append(
                {
                    "run_id": run_id,
                    "seq": seq,
                    "session": _day(item["session"]),
                    "ticker": str(item.get("symbol")),
                    "type": item["type"],
                    "amount": amount,
                    "split_factor": _number(item.get("split_factor"))
                    if item["type"] == "split"
                    else None,
                    "quantity_after": quantity_after,
                }
            )
        elif kind == "order":
            index, place, moment, event = item
            order = orders[index]
            seq += 1
            first_seq.setdefault(index, seq)
            symbol = order.get("symbol")
            ticker = _known(
                symbol if isinstance(symbol, str) else None, "symbol", order, index
            )
            status = event.get("status")
            status = _known(
                status if isinstance(status, str) else None,
                "status",
                order,
                index,
                moment,
            )
            # Open across a split: its stored shares are today's, not the shares ordered.
            rescaled = any(
                first_day[index]
                < day
                <= (last_day[index] if not _is_open(order) else "9999")
                for day in splits.get(ticker, ())
            )
            filled = _known(
                _shares(event.get("fill_quantity")),
                "fill_quantity",
                order,
                index,
                moment,
            )
            price = _number(event.get("fill_price")) if filled else None
            costs = event.get("costs") if isinstance(event.get("costs"), dict) else {}
            row = {
                "run_id": run_id,
                "seq": seq,
                "order_ref": first_seq[index],
                "time": datetime.fromisoformat(moment)
                if len(moment) > 10
                else datetime.fromisoformat(moment + "T00:00:00"),
                "session": _day(moment),
                "submitted_for": _day(order.get("submitted_for") or moment),
                "ticker": ticker,
                "order_type": order.get("order_type"),
                "status": status,
                "expired": int(bool(order.get("expired")) and status == "canceled"),
                "quantity": None if rescaled else _shares(order.get("quantity")),
                "fill_quantity": filled,
                "fill_price": price,
                "fee": _number(event.get("fee")),
                "slippage": _number(costs.get("slippage")),
                "setup": order.get("setup"),
                "tag": order.get("tag"),
                "BrokerId": [],
            }
            rows["run_order_event"].append(row)
            if filled:
                held[ticker] = held.get(ticker, 0) + filled
            fee = row["fee"]
            if cash_before is not None and (filled or fee):
                spent = (
                    None
                    if (filled and price is None) or fee is None
                    else filled * (price or 0.0) + fee
                )
                cash_before = None if spent is None else cash_before - spent
            if filled and price is not None:
                fills.setdefault(
                    (
                        ticker,
                        row["session"],
                        _price_key(price),
                        1 if filled > 0 else -1,
                    ),
                    (seq, order.get("setup")),
                )
        else:
            seq += 1
            day = str(item["session"])[:10]
            cash_before = _number(item.get("cash"))
            rows["run_close"].append(
                {
                    "run_id": run_id,
                    "session": _day(day),
                    "seq": seq,
                    "equity": _number(item.get("equity")),
                    "cash": cash_before,
                    "benchmark_closeunadj": _number(closes.get(day))
                    if raw_basis
                    else None,
                    "benchmark_distribution": paid.get(day),
                    "benchmark_split_factor": split_by.get(day),
                }
            )

    for index, trade in enumerate(lean_result.get("closedTrades") or []):
        symbols = trade.get("symbols") or [{}]
        ticker = str(symbols[0].get("value"))
        entry_day, exit_day = (
            _new_york_day(trade["entryTime"]),
            _new_york_day(trade["exitTime"]),
        )
        side = -1 if trade.get("direction") in (1, "Short", "short") else 1
        entry = fills.get(
            (ticker, entry_day, _price_key(float(trade["entryPrice"])), side)
        )
        closing = fills.get(
            (ticker, exit_day, _price_key(float(trade["exitPrice"])), -side)
        )
        rows["run_trade"].append(
            {
                "run_id": run_id,
                "trade_index": index,
                "ticker": ticker,
                "quantity": float(trade["quantity"]),
                "entryPrice": float(trade["entryPrice"]),
                "exitPrice": float(trade["exitPrice"]),
                "profitLoss": float(trade["profitLoss"]),
                "totalFees": float(trade["totalFees"]),
                "entry_session": entry_day,
                "exit_session": exit_day,
                "entry_seq": entry[0] if entry else None,
                "exit_seq": closing[0] if closing else None,
                "setup": entry[1] if entry else None,
            }
        )
    return rows


def _session_amounts(
    actions: Sequence[Mapping[str, Any]],
    cash_before: float | None,
    held: Mapping[str, int],
) -> list[tuple[bool, float | None]]:
    """For one session's cash events, in the record's order: whether each gets a row, and its amount.

    LEAN applies all of a session's dividends, then its splits, before the record is written, so
    every event of a session carries the same ``cash_after``: the cash after all of them. A
    dividend's amount is therefore worked out, ``distribution`` x ``quantity_after`` (LEAN pays
    on the shares held), and the session's splits get what is left of the cash change: the cash
    paid for a part of a share. An amount that can't be told apart is None: a dividend of a ticker
    that also splits that session (its shares when paid aren't recorded), and what is left when
    more than one held ticker splits.
    """
    splitting = {str(a.get("symbol")) for a in actions if a.get("type") == "split"}
    out: list[tuple[bool, float | None]] = []
    paid: float | None = 0.0
    split_places: list[int] = []
    for place, action in enumerate(actions):
        ticker, shares = (
            str(action.get("symbol")),
            _shares(action.get("quantity_after")),
        )
        was_held = bool(held.get(ticker))
        if (
            action.get("type") == "split"
            and shares is not None
            and (shares or was_held)
        ):
            split_places.append(place)
            out.append((True, None))
        elif (
            action.get("type") == "dividend"
            and shares is not None
            and (shares or (was_held and ticker in splitting))
        ):
            distribution = _number(action.get("distribution"))
            amount = (
                None
                if distribution is None or ticker in splitting
                else distribution * shares
            )
            paid = None if amount is None or paid is None else paid + amount
            out.append((True, amount))
        else:
            out.append((False, None))
    after = _number(actions[-1].get("cash_after"))
    if (
        split_places
        and paid is not None
        and after is not None
        and cash_before is not None
    ):
        left = after - cash_before - paid
        left = 0.0 if abs(left) < _CENT / 2 else left
        if len(split_places) == 1 or left == 0.0:
            for place in split_places:
                out[place] = (True, left)
    return out


def _is_open(order: Mapping[str, Any]) -> bool:
    return order.get("status") in ("pending", "partially_filled")


def check(
    rows: Rows, record: Mapping[str, Any], lean_result: Mapping[str, Any]
) -> tuple[list[str], int]:
    """Why the rows can't be marked loaded (empty when they can), and the sessions whose cash had a
    missing figure.

    - Shares: the order rows' fills, reset to ``quantity_after`` at a split, equal the record's
      positions at every close.
    - Cash: the previous close's cash, plus the session's cash events, minus what its fills cost
      with their fees, equals the record's cash at every close within a cent.
    - Cash events: a session's amounts sum to the change the record's ``cash_after`` shows across
      its events, within a cent, when every amount is known.
    - Numbers: the numbered rows run 1, 2, ... with none missing or repeated.
    - Trades: as many as LEAN's ``totalNumberOfTrades``, summing to its ``totalProfitLoss`` within a cent.
    """
    failures: list[str] = []
    numbered = sorted(
        ((row["seq"], table, row) for table in NUMBERED for row in rows[table]),
        key=lambda r: r[0],
    )
    seqs = [seq for seq, _, _ in numbered]
    if seqs != list(range(1, len(seqs) + 1)):
        highest = max(seqs, default=0)
        failures.append(
            f"row numbers: {len(seqs)} rows but the highest seq is {highest}"
        )

    positions = {
        str(s["session"])[:10]: s.get("positions")
        for s in record.get("sessions") or []
        if isinstance(s, dict)
    }
    spec = record.get("run_spec") if isinstance(record.get("run_spec"), dict) else {}
    cash: float | None = _number(spec.get("cash"))
    known = cash is not None
    held: dict[str, int] = {}
    unchecked = 0
    closes_seen = 0
    after_by_day = {
        str(a["session"])[:10]: _number(a.get("cash_after"))
        for a in record.get("corporate_actions") or []
        if isinstance(a, dict) and a.get("session")
    }
    event_sums: dict[str, float | None] = {}
    for row in rows["run_cash_event"]:
        day = row["session"].isoformat()
        so_far = event_sums.get(day, 0.0)
        event_sums[day] = (
            None if so_far is None or row["amount"] is None else so_far + row["amount"]
        )
    for _, table, row in numbered:
        if table == "run_cash_event" and row["session"].isoformat() in event_sums:
            # The session's first cash event: its events' amounts against the record's cash change.
            day = row["session"].isoformat()
            summed, after = event_sums.pop(day), after_by_day.get(day)
            if (
                known
                and summed is not None
                and after is not None
                and abs(after - cash - summed) > _CENT
            ):
                failures.append(
                    f"cash events on {day}: amounts sum to {summed:.2f},"
                    f" the record's cash changed by {after - cash:.2f}"
                )
        if table == "run_order_event":
            if row["fill_quantity"]:
                held[row["ticker"]] = held.get(row["ticker"], 0) + row["fill_quantity"]
                if row["fill_price"] is None or row["fee"] is None:
                    known = False
                elif known:
                    cash -= row["fill_quantity"] * row["fill_price"] + row["fee"]
            elif row["fee"] and known:
                cash -= row["fee"]
        elif table == "run_cash_event":
            if row["type"] == "split":
                held[row["ticker"]] = row["quantity_after"]
            if row["amount"] is None:
                known = False
            elif known:
                cash += row["amount"]
        else:
            closes_seen += 1
            day = row["session"].isoformat()
            stored = positions.get(day)
            mine = {ticker: shares for ticker, shares in held.items() if shares}
            theirs = {
                str(t): _shares(p.get("quantity"))
                for t, p in (stored or {}).items()
                if isinstance(p, dict) and _number(p.get("quantity"))
            }
            if not isinstance(stored, dict):
                failures.append(
                    f"shares on {day}: the record has no positions for the session"
                )
            elif mine != theirs:
                ticker = min(
                    t
                    for t in mine.keys() | theirs.keys()
                    if mine.get(t) != theirs.get(t)
                )
                failures.append(
                    f"shares on {day}: {ticker} is {mine.get(ticker, 0)} from the rows,"
                    f" {theirs.get(ticker, 0)} in the record"
                )
            if not known or row["cash"] is None:
                unchecked += 1
            elif abs(cash - row["cash"]) > _CENT:
                failures.append(
                    f"cash on {day}: {cash:.2f} from the rows, {row['cash']:.2f} in the record"
                )
            cash, known = row["cash"], row["cash"] is not None
    if closes_seen != len(positions):
        failures.append(
            f"closes: {closes_seen} rows but the record has {len(positions)} sessions"
        )

    stats = (
        lean_result.get("tradeStatistics")
        if isinstance(lean_result.get("tradeStatistics"), dict)
        else {}
    )
    count, total = (
        _number(stats.get("totalNumberOfTrades")),
        _number(stats.get("totalProfitLoss")),
    )
    trades = rows["run_trade"]
    if count is None or total is None:
        failures.append(
            "trades: LEAN's totalNumberOfTrades or totalProfitLoss is missing from the result"
        )
    else:
        if len(trades) != count:
            failures.append(
                f"trades: {len(trades)} rows but LEAN's totalNumberOfTrades is {count:g}"
            )
        summed = math.fsum(row["profitLoss"] for row in trades)
        if abs(summed - total) > _CENT:
            failures.append(
                f"trades: profitLoss sums to {summed:.2f} but LEAN's totalProfitLoss is {total:.2f}"
            )
    return failures[:20], unchecked


# ---------------------------------------------------------------------------------------------
# Reading the stored record.


def parse_record(text: str) -> dict[str, Any]:
    """The record's JSON without its decisions and slot records, which are read past one item at
    a time: they are most of a record of up to 200 MB, and no row is built from them."""
    at = text.index("{") + 1
    out: dict[str, Any] = {}
    while True:
        while text[at] in _GAP:
            at += 1
        if text[at] == "}":
            return out
        key, at = _DECODER.raw_decode(text, at)
        while text[at] in _GAP:
            at += 1
        if key in _UNREAD and text[at] == "[":
            at += 1
            while True:
                while text[at] in _GAP:
                    at += 1
                if text[at] == "]":
                    at += 1
                    break
                _, at = _DECODER.raw_decode(text, at)
        else:
            out[key], at = _DECODER.raw_decode(text, at)


def _unlisted(text: str) -> dict[str, Any]:
    """What :func:`parse_record` gives, from a record stored in parts (#1669): only the parts used are decoded."""
    record = RecordFile.of_text(text).part(set(LISTS) - _UNREAD)
    return {key: value for key, value in record.items() if key not in _UNREAD}


def _artifact_text(client: Any, run_id: str, artifact_type: str) -> str | None:
    """One stored artifact's JSON text: one query, no join; None when the run has none."""
    found = client.query(
        "SELECT artifact_json FROM strategy_run_artifacts FINAL"
        f" WHERE run_id = %(run_id)s AND artifact_type = '{artifact_type}' LIMIT 1",
        parameters={"run_id": run_id},
        settings=READ,
    )
    if not found.result_rows:
        return None
    text = decode_artifact(found.result_rows[0][0])
    return text if isinstance(text, str) else json.dumps(text)


def read_run(
    client: Any, run_id: str
) -> tuple[dict[str, Any], dict[str, Any], str] | str:
    """The run's record, LEAN's ``totalPerformance`` and the record's SHA-256; or why not."""
    try:
        text = _artifact_text(client, run_id, "v3_sessions")
        if text is None:
            return "it has no v3_sessions record"
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        record = _unlisted(text) if is_record_file(text) else parse_record(text)
        del text
        result_text = _artifact_text(client, run_id, "backtest_results")
        if result_text is None:
            return "it has no backtest_results"
        performance = json.loads(result_text).get("totalPerformance")
    except (
        ValueError,
        TypeError,
        IndexError,
        AttributeError,
        RecursionError,
        ArtifactCodecError,
    ) as error:
        return f"its stored record can't be read ({type(error).__name__})"
    if not isinstance(performance, dict):
        return "its backtest_results has no totalPerformance"
    return record, performance, digest


# ---------------------------------------------------------------------------------------------
# Plan and load.


def _tables_present(client: Any) -> set[str]:
    names = ", ".join(f"'{name}'" for name in (*TABLES, MARKER))
    found = client.query(
        f"SELECT name FROM system.tables WHERE database = currentDatabase() AND name IN ({names})",
        settings=READ,
    )
    return {row[0] for row in found.result_rows}


def create_tables(client: Any) -> None:
    """Create the tables that are missing; an existing table is left as it is."""
    for statement in split_sql_statements(SCHEMA_FILE.read_text(encoding="utf-8")):
        client.command(statement)


def run_state(client: Any, run_id: str, tables: set[str]) -> dict[str, Any]:
    """What the plan says of one run, from small columns only (never ``artifact_json``).

    ``state`` is ``loaded``, ``stale``, ``not loaded`` or ``can't be loaded``.
    """
    parameters = {"run_id": run_id}
    run = client.query(
        "SELECT period_start, period_end, total_orders FROM strategy_runs FINAL WHERE run_id = %(run_id)s LIMIT 1",
        parameters=parameters,
        settings=READ,
    ).result_rows
    stored = dict(
        client.query(
            "SELECT toString(artifact_type), toUnixTimestamp(created_at) FROM strategy_run_artifacts FINAL"
            " WHERE run_id = %(run_id)s AND artifact_type IN ('v3_sessions', 'backtest_results')",
            parameters=parameters,
            settings=READ,
        ).result_rows
    )
    marker = []
    if MARKER in tables:
        marker = client.query(
            "SELECT projector_version, toUnixTimestamp(record_created_at), rows, trades FROM run_result_load FINAL"
            " WHERE run_id = %(run_id)s LIMIT 1",
            parameters=parameters,
            settings=READ,
        ).result_rows
    state = {
        "run_id": run_id,
        "record_created_at": stored.get("v3_sessions"),
        "marker": marker[0] if marker else None,
        "period": f"{run[0][0]} to {run[0][1]}, {run[0][2]} orders"
        if run
        else "not in strategy_runs",
    }
    missing = [
        name for name in ("v3_sessions", "backtest_results") if name not in stored
    ]
    if missing:
        state.update(
            state="can't be loaded", why="it has no " + " and no ".join(missing)
        )
    elif not marker:
        state.update(state="not loaded", why="no marker")
    elif marker[0][0] != PROJECTOR_VERSION:
        state.update(
            state="stale",
            why=f"loaded by projector version {marker[0][0]}, now {PROJECTOR_VERSION}",
        )
    elif marker[0][1] != stored["v3_sessions"]:
        state.update(state="stale", why="its record was stored again since the load")
    else:
        state.update(state="loaded", why=f"{marker[0][2]} rows, {marker[0][3]} trades")
    return state


def _delete(client: Any, run_id: str, tables: Iterable[str]) -> None:
    for table in tables:
        client.command(
            f"DELETE FROM {table} WHERE run_id = %(run_id)s",
            parameters={"run_id": run_id},
            settings=DELETE,
        )


def _epoch(moment: datetime) -> int:
    """A New York wall time as seconds since the epoch, so no client or server time zone is applied."""
    return int(moment.replace(tzinfo=_NEW_YORK).timestamp())


def _insert(client: Any, table: str, rows: Sequence[Mapping[str, Any]]) -> None:
    if not rows:
        return
    names = COLUMNS[table]
    data = [[_epoch(row[n]) if n == "time" else row[n] for n in names] for row in rows]
    client.insert(table, data, column_names=list(names))


def _stored_counts(client: Any, run_id: str) -> tuple[int, int, int]:
    """Numbered rows stored, their highest seq, and trades stored, for one run."""
    numbered = " UNION ALL ".join(
        f"SELECT seq FROM {table} FINAL WHERE run_id = %(run_id)s" for table in NUMBERED
    )
    count, highest = client.query(
        f"SELECT count(), max(seq) FROM ({numbered})",
        parameters={"run_id": run_id},
        settings=READ,
    ).result_rows[0]
    trades = client.query(
        "SELECT count() FROM run_trade FINAL WHERE run_id = %(run_id)s",
        parameters={"run_id": run_id},
        settings=READ,
    ).result_rows[0][0]
    return int(count), int(highest or 0), int(trades)


def load_run(
    client: Any,
    run_id: str,
    *,
    reload: bool = False,
    dry_run: bool = False,
    tables: set[str] | None = None,
) -> dict[str, Any]:
    """Load one run: delete its marker, then its rows; insert; check; write the marker last.

    The rows are checked before anything is deleted or inserted, and counted again once stored. A
    failed check leaves the run with no rows and no marker. ``dry_run`` builds and checks only.
    """
    started = clock.monotonic()
    tables = _tables_present(client) if tables is None else tables
    state = run_state(client, run_id, tables)
    out: dict[str, Any] = {"run_id": run_id, "ok": False, "state": state["state"]}

    def done(**more: Any) -> dict[str, Any]:
        return {**out, **more, "seconds": round(clock.monotonic() - started, 1)}

    if state["state"] == "can't be loaded":
        return done(why=state["why"])
    if state["state"] == "loaded" and not reload and not dry_run:
        return done(ok=True, skipped=True, why="already loaded: " + state["why"])
    read = read_run(client, run_id)
    if isinstance(read, str):
        return done(why=read)
    record, lean_result, digest = read
    try:
        rows = project(record, lean_result, run_id)
    except (KeyError, ValueError, TypeError, AttributeError, IndexError) as error:
        return done(
            why=f"its record can't be turned into rows ({type(error).__name__}: {error})"
        )
    failures, unchecked = check(rows, record, lean_result)
    counts = {table: len(rows[table]) for table in TABLES}
    numbered = sum(counts[table] for table in NUMBERED)
    out.update(counts=counts, sessions_cash_unchecked=unchecked)
    if dry_run:
        return done(ok=not failures, failures=failures)

    present = tuple(table for table in (MARKER, *TABLES) if table in tables)
    try:
        _delete(client, run_id, present)  # the marker first
        if failures:
            return done(failures=failures)
        for table in TABLES:
            _insert(client, table, rows[table])
        stored = _stored_counts(client, run_id)
        if stored != (numbered, numbered, counts["run_trade"]):
            _delete(client, run_id, TABLES)
            return done(
                failures=[
                    (
                        f"stored rows: {stored[0]} numbered rows with highest seq {stored[1]} and"
                        f" {stored[2]} trades, but {numbered} and {counts['run_trade']} were built"
                    )
                ]
            )
        client.insert(
            MARKER,
            [
                [
                    run_id,
                    PROJECTOR_VERSION,
                    numbered,
                    counts["run_trade"],
                    unchecked,
                    int(state["record_created_at"]),
                    digest,
                ]
            ],
            column_names=list(COLUMNS[MARKER]),
        )
    except Exception as error:  # noqa: BLE001 - a database error fails this run only; the next run goes on
        why = f"the database refused a statement ({type(error).__name__}: {str(error).splitlines()[0][:200]})"
        try:
            _delete(
                client, run_id, present
            )  # the marker first again: no marker, then no rows
        except Exception:  # noqa: BLE001
            why += "; its rows could not be deleted afterwards, so delete them by hand before reading the tables"
        return done(failures=[why])
    return done(ok=True)


def _line(result: Mapping[str, Any]) -> str:
    head = f"{result['run_id']}: "
    if result.get("skipped"):
        return head + f"skipped, {result['why']} ({result['seconds']} s)"
    if "counts" not in result:
        return head + f"FAILED, can't be loaded: {result['why']}"
    counts = ", ".join(f"{table} {count}" for table, count in result["counts"].items())
    tail = f"{counts}; cash unchecked on {result['sessions_cash_unchecked']} sessions; {result['seconds']} s"
    if result["ok"]:
        return head + f"pass; {tail}"
    return (
        head
        + "FAILED; "
        + tail
        + "".join(f"\n  - {failure}" for failure in result.get("failures", ()))
    )


def main(argv: Sequence[str] | None = None, client: Any = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m sigmarail.features.run_results",
        description="Load named backtest runs' results into the run result tables (ADR 0162).",
    )
    parser.add_argument(
        "--run",
        action="append",
        required=True,
        metavar="RUN_ID",
        help="A run to load, by its full id; repeat for more. Runs load in the order given.",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Write nothing and read no record: say whether each run is loaded, stale or not loaded.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Write nothing: read each record, build its rows and run the checks.",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Load a run again even when its marker is current.",
    )
    args = parser.parse_args(argv)
    if client is None:
        from ..database import get_client

        client = get_client()

    tables = _tables_present(client)
    missing = sorted({*TABLES, MARKER} - tables)
    if args.plan:
        if missing:
            print(
                f"Tables not created yet ({', '.join(missing)}): a load creates them."
            )
        for run_id in args.run:
            state = run_state(client, run_id, tables)
            print(f"{run_id}: {state['state']} ({state['why']}); {state['period']}")
        return 0
    if missing and not args.dry_run:
        create_tables(client)
        tables = _tables_present(client)
        print(f"Created {', '.join(missing)}.")
    failed = 0
    for run_id in args.run:  # one at a time
        result = load_run(
            client, run_id, reload=args.reload, dry_run=args.dry_run, tables=tables
        )
        failed += not result["ok"]
        print(_line(result), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
