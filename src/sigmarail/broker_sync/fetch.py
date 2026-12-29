"""Reads every linked account from SnapTrade. Every call here only reads."""

from __future__ import annotations

import json
import logging
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from sigmarail.broker_sync.bundle import REQUESTS, STALE, VERSION, BrokerSyncError, check_rows, is_stale, utc_milliseconds

PAGE_SIZE = 1000
#: SnapTrade gives 30 days of orders unless asked, and 90 at most.
ORDER_DAYS = 90
TIMEOUT_SECONDS = 60
TRIES = 4
LONGEST_WAIT_SECONDS = 65


def _credentials() -> Tuple[str, str, str, str]:
    """Client id, consumer key, user id and user secret. An environment variable wins over the config file."""
    override = os.environ.get("SNAPTRADE_CONFIG_PATH", "").strip()
    path = Path(override).expanduser() if override else Path.home() / ".snaptrade" / "config.json"
    config: Any = {}
    if path.is_file():
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            config = None
        if not isinstance(config, dict):
            raise BrokerSyncError("The SnapTrade config file is not a JSON object.")
    names = ("client_id", "consumer_key", "user_id", "user_secret")
    values = [os.environ.get(f"SNAPTRADE_{name.upper()}") or str(config.get(name) or "") for name in names]
    missing = [f"SNAPTRADE_{name.upper()}" for name, value in zip(names, values) if not value]
    if missing:
        raise BrokerSyncError(f"Missing SnapTrade credentials: {', '.join(missing)}.")
    return values[0], values[1], values[2], values[3]


def build_client() -> Tuple[Any, Dict[str, str]]:
    """The SDK's client, and the user fields every call takes."""
    client_id, consumer_key, user_id, user_secret = _credentials()
    try:
        from snaptrade_client import SnapTrade, SnapTradeAuth
    except ImportError:
        raise BrokerSyncError("The SnapTrade SDK is missing. Install the broker-sync extra.") from None
    client = SnapTrade(auth=SnapTradeAuth.commercial_api_key(client_id=client_id, consumer_key=consumer_key))
    # Both log request URLs, which hold the user secret. The SDK resets its level when a client is made.
    for name in ("snaptrade_client", "urllib3"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    return client, {"user_id": user_id, "user_secret": user_secret}


def _call(method: Callable[..., Any], sleep: Callable[[float], None], **arguments: Any) -> Any:
    """One request's JSON answer. Waits and asks again when SnapTrade says the rate limit is reached."""
    for attempt in range(1, TRIES + 1):
        try:
            return method(timeout=TIMEOUT_SECONDS, **arguments).body
        except Exception as error:
            if getattr(error, "status", None) != 429 or attempt == TRIES:
                raise
            asked = str((getattr(error, "headers", None) or {}).get("Retry-After", ""))
            sleep(min(int(asked) if asked.isdigit() else 30, LONGEST_WAIT_SECONDS))


def _listed(body: Any, key: str) -> Any:
    if not isinstance(body, dict) or key not in body:
        raise BrokerSyncError(f"the answer has no {key}")
    return body[key]


def _activities(method: Callable[..., Any], sleep: Callable[[float], None], **arguments: Any) -> List[Any]:
    """Every page. The request fails when a page does, or when SnapTrade's own count is missing or not reached."""
    rows: List[Any] = []
    while True:
        body = _call(method, sleep, offset=len(rows), limit=PAGE_SIZE, **arguments)
        page = check_rows("activities", _listed(body, "data"))
        rows += page
        total = (body.get("pagination") or {}).get("total")
        if not isinstance(total, int):
            raise BrokerSyncError("SnapTrade does not say how many activities there are")
        if not page or len(rows) >= total:
            break
    if len(rows) < total:
        raise BrokerSyncError("the pages hold fewer rows than SnapTrade counts")
    return rows


def _saved(request: str, read: Callable[[], Any]) -> Dict[str, Any]:
    """What the file keeps of one request: its rows, or that it failed. An exception's text is never kept."""
    try:
        return {"status": "ok", "rows": check_rows(request, read())}
    except BrokerSyncError as error:
        return {"status": "failed", "error": str(error)}
    except Exception as error:
        status = getattr(error, "status", None)
        return {"status": "failed", "error": type(error).__name__ + (f" {status}" if isinstance(status, int) else "")}


def _last_completed_weekday(now: datetime) -> date:
    """The latest weekday before today in New York."""
    day = now.astimezone(ZoneInfo("America/New_York")).date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def _synced_on(value: Any) -> Optional[date]:
    """The New York day of a sync time, or None when there is no time to read."""
    try:
        if len(str(value)) == 10:  # a day with no time
            return date.fromisoformat(str(value))
        return utc_milliseconds(datetime.fromisoformat(str(value).replace("Z", "+00:00"))).astimezone(
            ZoneInfo("America/New_York")
        ).date()
    except ValueError:
        return None


def _why_not(account: Dict[str, Any], request: str, connections: Dict[str, Any], now: datetime) -> Optional[str]:
    """Why SnapTrade's answer can't be taken as the account's state, or None when it can."""
    kind = {"positions": "holdings", "balances": "holdings", "activities": "transactions"}.get(request)
    status = (account.get("sync_status") or {}).get(kind) or {}
    # Out of date comes first: the load leaves out the account's cached balance only for these reasons.
    stale = _why_stale(account, status, connections, now) if kind == "holdings" else None
    if stale:
        return stale
    # Its copy is missing or half done, so an empty answer doesn't mean an empty account.
    if status.get("initial_sync_completed") is False or status.get("holdings_unavailable"):
        return "SnapTrade has not finished reading the account"
    return None


def _why_stale(
    account: Dict[str, Any], status: Dict[str, Any], connections: Dict[str, Any], now: datetime
) -> Optional[str]:
    """Which of the ``STALE`` reasons holds for the account's holdings, or None."""
    disabled, unknown, no_time, too_old = STALE
    # A disabled connection still answers, with the last state SnapTrade read.
    connection = connections.get(account.get("brokerage_authorization")) or {}
    if connection.get("disabled"):
        return disabled
    if connection.get("disabled") is None:
        return unknown
    synced_on = _synced_on(status.get("last_successful_sync"))
    if synced_on is None:
        return no_time
    return too_old if synced_on < _last_completed_weekday(now) else None


def fetch(client: Any, user: Dict[str, str], *, now: datetime, sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    api = client.account_information
    accounts = _saved("accounts", lambda: _call(api.list_user_accounts, sleep, **user))
    if accounts.get("rows") == []:
        accounts = {"status": "failed", "error": "SnapTrade lists no accounts"}

    # If this fails, no connection is known to work, and every account's holdings are refused.
    listed = _saved("connections", lambda: _call(client.connections.list_brokerage_authorizations, sleep, **user))
    connections = {connection["id"]: connection for connection in listed.get("rows", [])}

    def read(request: str, account: Dict[str, Any]) -> Any:
        problem = _why_not(account, request, connections, now)
        if problem:
            raise BrokerSyncError(problem)
        whose = {"account_id": account["id"], **user}
        if request == "activities":
            return _activities(api.get_account_activities, sleep, **whose)
        if request == "positions":
            return _listed(_call(api.get_all_account_positions, sleep, **whose), "results")
        if request == "balances":
            return _call(api.get_user_account_balance, sleep, **whose)
        if request == "orders":
            return _call(api.get_user_account_orders, sleep, state="all", days=ORDER_DAYS, **whose)
        return _listed(_call(api.get_account_balance_history, sleep, **whose), "history")

    return {
        "version": VERSION,
        "fetched_at": utc_milliseconds(now.astimezone(timezone.utc)).isoformat(),
        "accounts": accounts,
        "by_account": {
            account["id"]: {request: _saved(request, lambda: read(request, account)) for request in REQUESTS}
            for account in accounts.get("rows", [])
        },
    }


def summary(bundle: Dict[str, Any]) -> Tuple[List[str], bool]:
    """Counts to print, and whether every request succeeded."""
    accounts = bundle["accounts"]
    if accounts["status"] != "ok":
        return [f"accounts: failed ({accounts['error']})"], False
    lines, complete = [f"accounts: {len(accounts['rows'])}"], True
    for request in REQUESTS:
        saved = [requests[request] for requests in bundle["by_account"].values()]
        lines.append(f"{request}: {sum(len(one.get('rows', [])) for one in saved)} rows")
        for error, count in sorted(Counter(one["error"] for one in saved if one["status"] != "ok").items()):
            lines.append(f"{request}: failed for {count} account(s) ({error})")
            complete = False
    stale = sum(is_stale(requests) for requests in bundle["by_account"].values())
    return [*lines, f"accounts whose holdings are out of date: {stale}"], complete
