"""The file ``fetch`` writes and ``load`` reads: SnapTrade's rows, and which requests failed."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, TextIO

FILE_NAME = "broker-sync.json"
VERSION = 2

#: What is asked for each account.
REQUESTS = ("activities", "positions", "balances", "orders", "balance_history")

#: The field each row must have, by request.
REQUIRED = {
    "accounts": "id",
    "connections": "id",
    "activities": "id",
    "positions": "instrument",
    "balances": "currency",
    "orders": "brokerage_order_id",
    "balance_history": "date",
}


#: Why SnapTrade's copy of an account's holdings can't be taken as today's.
STALE = (
    "the connection is disabled",
    "SnapTrade does not say whether the connection works",
    "SnapTrade gives no time for its last holdings sync",
    "the last holdings sync is before the last completed weekday",
)


class BrokerSyncError(Exception):
    """An error whose text is safe to print: it never holds account data or a credential."""


def check_rows(request: str, rows: Any) -> List[Dict[str, Any]]:
    """The rows, or an error when they are not the list of objects SnapTrade documents."""
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise BrokerSyncError("the answer is not a list of rows")
    if not all(row.get(REQUIRED[request]) for row in rows):
        raise BrokerSyncError(f"a row has no {REQUIRED[request]}")
    if request == "accounts" and len({row["id"] for row in rows}) < len(rows):
        raise BrokerSyncError("an account is listed twice")
    return rows


def is_stale(requests: Mapping[str, Any]) -> bool:
    """Whether the fetch refused this account's holdings as out of date."""
    return (requests.get("positions") or {}).get("error") in STALE


def write(directory: Path, bundle: Mapping[str, Any]) -> Path:
    path = directory / FILE_NAME
    text = json.dumps(bundle, default=str)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
    return path


def prepare_directory(directory: Path) -> Path:
    """The folder to save in, made if missing. Refused inside a git checkout, and where a fetch is already saved."""
    directory = directory.expanduser().resolve()
    if any((folder / ".git").exists() for folder in (directory, *directory.parents)):
        raise BrokerSyncError("The --out folder is inside a git checkout. Choose a folder outside any repository.")
    if (directory / FILE_NAME).exists():
        raise BrokerSyncError("The --out folder already holds a fetch. Choose a new folder.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    return directory


def read(source: str, stdin: TextIO) -> Dict[str, Any]:
    """The bundle in the folder ``source``, or on standard input when it is ``-``."""
    try:
        text = stdin.read() if source == "-" else (Path(source).expanduser() / FILE_NAME).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise BrokerSyncError(f"The --from folder has no {FILE_NAME}.") from None
    try:
        bundle = json.loads(text)
    except ValueError:
        raise BrokerSyncError("The fetch file is empty or cut short. Nothing was loaded.") from None
    if not isinstance(bundle, dict) or bundle.get("version") != VERSION:
        raise BrokerSyncError("This is not a fetch file this version can read. Nothing was loaded.")
    return bundle


def utc_milliseconds(value: datetime) -> datetime:
    """In UTC, cut to the milliseconds the tables store, so a stored time compares equal to the one sent."""
    value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)
