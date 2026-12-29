"""Adds a saved fetch to the ``broker_*`` tables. It only inserts, and inserts only what the tables lack.

Every time a row carries is the fetch's, so loading the same file twice adds nothing the second time.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from sigmarail.broker_sync import normalize
from sigmarail.broker_sync.bundle import BrokerSyncError, check_rows, is_stale, utc_milliseconds

Row = Dict[str, Any]

#: Set by hand on a stored account; SnapTrade knows none of them.
KEPT = (
    "account_source",
    "execution_tier",
    "management_kind",
    "model_ir_id",
    "allocation_book",
    "tracked_portfolio_slug",
    "live_deployment_id",
    "parent_run_id",
    "sync_enabled",
)

#: What makes an order's state a new one.
ORDER_TEXT = ("status", "action", "order_type", "time_in_force")
ORDER_NUMBERS = (
    "total_quantity",
    "open_quantity",
    "canceled_quantity",
    "filled_quantity",
    "execution_price",
    "limit_price",
    "stop_price",
)
ORDER_TIMES = ("time_placed", "time_executed", "time_updated")
ORDER_STATE = ORDER_TEXT + ORDER_NUMBERS + ORDER_TIMES

#: The tables in the order they are written, with the column whose range is printed.
TABLES = {
    "broker_accounts": None,
    "broker_activities": "trade_date",
    "broker_positions": "snapshot_at",
    "broker_balances": "snapshot_at",
    "broker_orders": "time_placed",
    "broker_equity_daily": "date",
}


def _stored(client: Any, columns: Sequence[str], table: str, key: str, ids: Sequence[str]) -> List[Row]:
    """The current stored rows of these accounts."""
    result = client.query(
        f"SELECT {', '.join(columns)} FROM {table} FINAL WHERE {key} IN {{ids:Array(String)}}", parameters={"ids": list(ids)}
    )
    return [dict(zip(columns, row)) for row in result.result_rows]


def _is_newer(fetched_at: datetime, stored: Optional[datetime]) -> bool:
    return stored is None or fetched_at > utc_milliseconds(stored)


def _once(rows: List[Row], column: str) -> List[Row]:
    """The rows, or an error when two would share a sort key: ClickHouse would keep only one of them."""
    if len({row[column] for row in rows}) < len(rows):
        raise BrokerSyncError(f"two rows have the same {column}")
    return rows


def _order_state(row: Row) -> Tuple[Any, ...]:
    return (
        *(row[name] for name in ORDER_TEXT),
        *(normalize.number(row, name) for name in ORDER_NUMBERS),
        *(row[name] and utc_milliseconds(row[name]) for name in ORDER_TIMES),
    )


class Plan:
    """The rows to insert, by table, and the requests or rows that could not be used."""

    def __init__(self) -> None:
        self.rows: Dict[str, List[Row]] = {table: [] for table in TABLES}
        self.failures: Counter = Counter()
        self.new_accounts = 0
        self.disabled_accounts = 0
        self.stale_accounts = 0

    def add(self, table: str, build: Callable[[], List[Row]]) -> bool:
        """Adds what ``build`` gives. One account's bad answer leaves out that account's rows for this table only."""
        try:
            self.rows[table] += build()
            return True
        except BrokerSyncError as error:
            self.failures[(table, str(error))] += 1
        except Exception as error:  # an unexpected shape; its text can hold account data
            self.failures[(table, type(error).__name__)] += 1
        return False


def _answer(requests: Mapping[str, Any], request: str) -> List[Row]:
    saved = requests.get(request) or {}
    if saved.get("status") != "ok":
        raise BrokerSyncError(f"the {request} request failed")
    return check_rows(request, saved.get("rows"))


def plan(client: Any, bundle: Mapping[str, Any]) -> Plan:
    if (bundle.get("accounts") or {}).get("status") != "ok":
        raise BrokerSyncError("The fetch could not list the accounts. Nothing was loaded.")
    accounts = check_rows("accounts", bundle["accounts"].get("rows"))
    fetched_at = utc_milliseconds(datetime.fromisoformat(bundle["fetched_at"]))
    # The market's own day: a fetch in the evening is already tomorrow in UTC.
    fetch_day = fetched_at.astimezone(ZoneInfo("America/New_York")).date()
    ids = [account["id"] for account in accounts]

    known = {
        row["id"]: row
        for row in _stored(client, ("id", "institution_name", *KEPT, "updated_at"), "broker_accounts", "id", ids)
    }
    activity_ids = {
        (row["account_id"], row["id"]) for row in _stored(client, ("account_id", "id"), "broker_activities", "account_id", ids)
    }
    orders: Dict[Tuple[str, str], Row] = {}
    for row in _stored(
        client, ("account_id", "brokerage_order_id", *ORDER_STATE, "updated_at"), "broker_orders", "account_id", ids
    ):
        # An order stored without a placed time has a row for each state; the newest is the current one.
        key = (row["account_id"], row["brokerage_order_id"])
        if key not in orders or row["updated_at"] > orders[key]["updated_at"]:
            orders[key] = row
    values = {
        (row["account_id"], row["date"]): row
        for row in _stored(client, ("account_id", "date", "source", "updated_at"), "broker_equity_daily", "account_id", ids)
    }
    snapshots = {}
    for table in ("broker_positions", "broker_balances"):
        result = client.query(
            f"SELECT account_id, max(snapshot_at) FROM {table} WHERE account_id IN {{ids:Array(String)}} GROUP BY account_id",
            parameters={"ids": ids},
        )
        snapshots[table] = dict(result.result_rows)

    made = Plan()
    for raw in accounts:
        account_id, stored = raw["id"], known.get(raw["id"])
        if stored and not stored["sync_enabled"]:
            made.disabled_accounts += 1
            continue
        made.new_accounts += stored is None
        requests = (bundle.get("by_account") or {}).get(account_id) or {}
        made.stale_accounts += is_stale(requests)

        def account_row() -> List[Row]:
            account = raw
            if is_stale(requests):
                # Its balance is the last one SnapTrade read, and a new row would date it to this fetch.
                if stored:
                    return []
                account = {**raw, "balance": None}
            row = normalize.account(account, fetched_at)
            if stored:
                row.update({name: stored[name] for name in KEPT})
                row["institution_name"] = row["institution_name"] or stored["institution_name"]
            return [row] if _is_newer(fetched_at, stored and stored["updated_at"]) else []

        def activity_rows() -> List[Row]:
            # A page boundary can repeat a row, so the last one with an id is kept.
            rows = {row["id"]: normalize.activity(row, account_id, fetched_at) for row in _answer(requests, "activities")}
            return [row for one, row in rows.items() if (account_id, one) not in activity_ids]

        def position_rows() -> List[Row]:
            return _once(normalize.positions(_answer(requests, "positions"), account_id, fetched_at), "symbol")

        def balance_rows() -> List[Row]:
            return _once(
                [normalize.balance(row, account_id, fetched_at) for row in _answer(requests, "balances")], "currency"
            )

        def if_newer(table: str, build: Callable[[], List[Row]]) -> Callable[[], List[Row]]:
            return lambda: build() if _is_newer(fetched_at, snapshots[table].get(account_id)) else []

        def order_rows() -> List[Row]:
            found = [normalize.order(row, account_id, fetched_at) for row in _answer(requests, "orders")]
            changed = []
            for row in _once(found, "brokerage_order_id"):
                current = orders.get((account_id, row["brokerage_order_id"]))
                if current:
                    # The placed time is in the sort key: another one would add a second order.
                    # The driver gives a stored time no zone, and would write it back as local time.
                    if current["time_placed"]:
                        row["time_placed"] = utc_milliseconds(current["time_placed"])
                    if not _is_newer(fetched_at, current["updated_at"]) or _order_state(row) == _order_state(current):
                        continue
                changed.append(row)
            return changed

        def history_rows() -> List[Row]:
            days: Dict[date, Row] = {}
            for row in _answer(requests, "balance_history"):
                value = normalize.history_value(row, account_id, fetched_at)
                if value and value["date"] < fetch_day and (account_id, value["date"]) not in values:
                    days[value["date"]] = value
            return list(days.values())

        def snapshot_rows() -> List[Row]:
            snapshot = normalize.snapshot_value(raw, position_rows(), balance_rows(), fetch_day, fetched_at)
            today = values.get((account_id, fetch_day))
            replaces = today is None or (today["source"] == "snapshot" and _is_newer(fetched_at, today["updated_at"]))
            return [snapshot] if snapshot and replaces else []

        made.add("broker_accounts", account_row)
        made.add("broker_activities", activity_rows)
        made.add("broker_positions", if_newer("broker_positions", position_rows))
        made.add("broker_balances", if_newer("broker_balances", balance_rows))
        made.add("broker_orders", order_rows)
        # Holdings that failed leave out the day's own value; the past days don't depend on them.
        if made.add("broker_equity_daily", history_rows):
            made.add("broker_equity_daily", snapshot_rows)
    return made


def refusal(made: Plan, new_accounts: Optional[int]) -> Optional[str]:
    """Why these rows may not be written, or None. ``new_accounts`` is the count a person has confirmed."""
    if made.new_accounts in (0, new_accounts):
        return None
    return (
        f"{made.new_accounts} account(s) are not stored yet. An account that was connected again has a new id, and its "
        f"history would be stored twice. If they are new, add --new-accounts {made.new_accounts}."
    )


def insert(client: Any, made: Plan, new_accounts: Optional[int] = None) -> None:
    refused = refusal(made, new_accounts)
    if refused:
        raise BrokerSyncError(f"Nothing was written. {refused}")
    for table, rows in made.rows.items():
        if rows:
            columns = list(rows[0])
            client.insert(
                table,
                [[row[column] for column in columns] for row in rows],
                column_names=columns,
                # A new account's whole history can span more months than ClickHouse takes in one insert.
                settings={"max_partitions_per_insert_block": 0},
            )


def summary(made: Plan, written: bool) -> List[str]:
    """Counts and date ranges only."""
    lines = []
    for table, rows in made.rows.items():
        line = f"{table}: {len(rows)} rows {'added' if written else 'to add'}"
        column = TABLES[table]
        days = [f"{row[column]:%Y-%m-%d}" for row in rows if column and row[column]]
        lines.append(line + (f", {min(days)} to {max(days)}" if days else ""))
    lines.append(f"accounts not stored before: {made.new_accounts}")
    lines.append(f"accounts skipped because their sync is off: {made.disabled_accounts}")
    lines.append(f"accounts whose holdings are out of date: {made.stale_accounts}")
    for (table, reason), count in sorted(made.failures.items()):
        lines.append(f"{table}: left out for {count} account(s) ({reason})")
    return lines
