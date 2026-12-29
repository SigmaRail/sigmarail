"""SnapTrade's JSON as ClickHouse rows, ported from an earlier sync. Each row's keys are its table's columns."""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sigmarail.broker_sync.bundle import BrokerSyncError, utc_milliseconds

Row = Dict[str, Any]

#: The live views leave out a position with exactly this ticker, so the stored value can't be renamed.
EMPTY_SNAPSHOT_TICKER = "__VERA_EMPTY_SNAPSHOT__"


def _json(value: Any) -> Optional[str]:
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, default=str, separators=(",", ":"))


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def number(row: Row, name: str) -> Optional[float]:
    """The field as a number, or None when SnapTrade gives none. A value that is no number is an error, not a None."""
    value = row.get(name)
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = math.nan
    if not math.isfinite(parsed):
        raise BrokerSyncError(f"{name} is not a number")
    return parsed


def moment(row: Row, name: str) -> Optional[datetime]:
    value = row.get(name)
    if value is None or value == "":
        return None
    try:
        return utc_milliseconds(datetime.fromisoformat(str(value).strip().replace("Z", "+00:00")))
    except ValueError:
        raise BrokerSyncError(f"{name} is not a date") from None


def account(row: Row, fetched_at: datetime) -> Row:
    is_paper = 1 if row.get("is_paper") else 0
    return {
        **{
            name: _text(row.get(name))
            for name in (
                "id",
                "brokerage_authorization",
                "name",
                "number",
                "institution_account_id",
                "institution_name",
                "status",
                "raw_type",
            )
        },
        **{name: moment(row, name) for name in ("created_date", "funding_date", "opening_date")},
        "is_paper": is_paper,
        "account_source": "snaptrade",
        "execution_tier": "broker_paper" if is_paper else "production",
        "management_kind": "manual",
        "model_ir_id": "",
        "allocation_book": "",
        "tracked_portfolio_slug": "",
        "live_deployment_id": "",
        "parent_run_id": "",
        "sync_enabled": 1,
        "sync_status": _json(row.get("sync_status")) or "{}",
        "balance": _json(row.get("balance")) or "{}",
        **{name: _json(row.get(name)) for name in ("meta", "portfolio_group", "cash_restrictions")},
        "payload": _json(row),
        "updated_at": fetched_at,
    }


def activity(row: Row, account_id: str, fetched_at: datetime) -> Row:
    return {
        "account_id": account_id,
        **{name: _text(row.get(name)) for name in ("id", "type", "description", "institution", "option_type")},
        **{name: moment(row, name) for name in ("trade_date", "settlement_date")},
        **{name: number(row, name) for name in ("amount", "units", "price", "fee", "fx_rate")},
        "external_reference_id": _text(row.get("external_reference_id")) or None,
        **{
            name: _json(row.get(name))
            for name in ("symbol", "currency", "option_symbol", "currency_universal_symbol")
        },
        "payload": _json(row),
        "updated_at": fetched_at,
    }


def positions(rows: List[Row], account_id: str, fetched_at: datetime) -> List[Row]:
    """One row a holding, or the marker row when the account holds nothing, so the newest snapshot is the empty one."""
    if not rows:
        ticker = EMPTY_SNAPSHOT_TICKER
        return [
            {
                "account_id": account_id,
                "snapshot_at": fetched_at,
                "symbol": _json(
                    {"symbol": {"symbol": ticker, "raw_symbol": ticker, "description": "Empty holdings snapshot marker"}}
                ),
                "units": 0.0,
                "price": 0.0,
                "open_pnl": 0.0,
                "average_purchase_price": None,
                "cash_equivalent": 0,
                "currency": _json({"code": "USD"}),
                "tax_lots": None,
                "payload": _json({"empty_snapshot": True}),
                "updated_at": fetched_at,
            }
        ]
    return [_position(row, account_id, fetched_at) for row in rows]


def _position(row: Row, account_id: str, fetched_at: datetime) -> Row:
    instrument, currency = row["instrument"], row.get("currency")
    units, price, cost = (number(row, name) for name in ("units", "price", "cost_basis"))
    cash_equivalent = row.get("cash_equivalent")
    if cash_equivalent is None:
        cash_equivalent = isinstance(instrument, dict) and instrument.get("kind") in ("cash", "currency")
    return {
        "account_id": account_id,
        "snapshot_at": fetched_at,
        "symbol": _json({"symbol": instrument}),
        "units": units,
        "price": price,
        "open_pnl": None if None in (units, price, cost) else (price - cost) * units,
        "average_purchase_price": cost,
        "cash_equivalent": 1 if cash_equivalent else 0,
        "currency": _json({"code": currency} if isinstance(currency, str) else currency),
        "tax_lots": _json(row.get("tax_lots")),
        "payload": _json(row),
        "updated_at": fetched_at,
    }


def balance(row: Row, account_id: str, fetched_at: datetime) -> Row:
    return {
        "account_id": account_id,
        "snapshot_at": fetched_at,
        "currency": _json(row["currency"]),
        "cash": number(row, "cash"),
        "buying_power": number(row, "buying_power"),
        "payload": _json(row),
        "updated_at": fetched_at,
    }


def order(row: Row, account_id: str, fetched_at: datetime) -> Row:
    return {
        "account_id": account_id,
        **{
            name: _text(row.get(name))
            for name in ("brokerage_order_id", "status", "action", "order_type", "time_in_force")
        },
        **{
            name: _text(row.get(name)) or None
            for name in ("total_quantity", "open_quantity", "canceled_quantity", "filled_quantity")
        },
        **{name: number(row, name) for name in ("execution_price", "limit_price", "stop_price")},
        **{name: moment(row, name) for name in ("time_placed", "time_executed", "time_updated")},
        **{
            name: _json(row.get(name))
            for name in ("universal_symbol", "option_symbol", "quote_universal_symbol", "child_brokerage_order_ids")
        },
        "payload": _json(row),
        "updated_at": fetched_at,
    }


def history_value(row: Row, account_id: str, fetched_at: datetime) -> Optional[Row]:
    """One past day's value, or None when SnapTrade gives the day no value."""
    total, day = number(row, "total_value"), moment(row, "date")
    if total is None:
        return None
    return _equity(account_id, day.date(), total, None, None, "balance_history", fetched_at)


def snapshot_value(raw_account: Row, holdings: List[Row], cash_rows: List[Row], day: date, fetched_at: datetime) -> Optional[Row]:
    """The fetch day's own value, or None when SnapTrade gives no total: it is never guessed from the parts."""
    total = number((raw_account.get("balance") or {}).get("total") or {}, "amount")
    currencies = {row["currency"] for row in cash_rows} | {row["currency"] for row in holdings if row["units"]}
    codes = {json.loads(currency or "{}").get("code") for currency in currencies} - {None}
    cash = invested = None
    if len(codes) <= 1:  # amounts in two currencies don't add up
        if cash_rows and all(row["cash"] is not None for row in cash_rows):
            cash = sum(row["cash"] for row in cash_rows)
        if all(None not in (row["units"], row["price"]) for row in holdings):
            invested = sum(row["units"] * row["price"] for row in holdings) or None
    if total is None or (total == 0 and (cash or invested or len(codes) > 1)):
        return None
    return _equity(raw_account["id"], day, total, cash, invested, "snapshot", fetched_at)


def _equity(
    account_id: str, day: date, total: float, cash: Optional[float], invested: Optional[float], source: str, fetched_at: datetime
) -> Row:
    return {
        "account_id": account_id,
        "date": day,
        "total_equity": total,
        "cash": cash,
        "invested_value": invested,
        "source": source,
        "updated_at": fetched_at,
    }
