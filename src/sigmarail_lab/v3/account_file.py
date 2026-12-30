"""A paper deployment's saved account: one file, written whole or not at all (ADR 0150 rule 4, #1580).

LEAN's paper broker keeps the account in memory, so this file is the account: cash, sale proceeds
that haven't settled, shares held, orders, the strategy's state and the sales waiting on their
stop, and the splits and dividends applied so far. The engine writes it
(:mod:`sigmarail_lab.v3.paper_account`); the runner reads it for the cash and holdings LEAN starts
with, for the tickers each session's file must have and for the days whose splits are still due.

A file that can't be read whole, is of another version or belongs to another deployment or run
package is an :class:`AccountFileError`. So is a missing file once the deployment has a session on
record. Neither is ever read as an empty account.

This module imports nothing from LEAN: the runner has no LEAN.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from sigmarail_lab.v3.durable_files import replace_file
from sigmarail_lab.v3.order_records import is_open

ACCOUNT_FILE = "paper-account.json"
KIND = "sigmarail.paper_account"
VERSION = 3

#: Every field of the file, besides the checksum. One missing means the file isn't whole.
#: ``results_seq`` is the highest numbered line of the sessions index this account reflects, and
#: ``close_priced`` the last session whose close its prices are of (ADR 0161).
FIELDS = ("kind", "version", "deployment", "run_package", "saved_at", "last_session", "cash", "unsettled", "holdings",
          "prices", "orders", "fills", "state", "protection", "corporate_actions", "results_seq", "close_priced")
#: Version 2 had neither: it is read once, as an account that reflects no numbered line and no close.
_BEFORE_RESULTS = (2, tuple(f for f in FIELDS if f not in ("results_seq", "close_priced")))


class AccountFileError(RuntimeError):
    """The saved account can't be used, so the deployment doesn't start."""


def _canonical(document: Mapping[str, Any]) -> bytes:
    return json.dumps(document, separators=(",", ":"), sort_keys=True, default=str, allow_nan=False).encode("utf-8")


def _checksum(document: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(_canonical(document)).hexdigest()


def write_account(path: Path, account: Mapping[str, Any]) -> None:
    """Replace the file. A crash at any point leaves the last complete one."""
    # Through JSON once, so the checksum is of exactly what a reader parses.
    document = json.loads(_canonical({"kind": KIND, "version": VERSION, **account}))
    if set(document) != set(FIELDS):
        raise ValueError(f"the account has the wrong fields: {sorted(set(document) ^ set(FIELDS))}")
    replace_file(path, _canonical({**document, "checksum": _checksum(document)}))


def read_account(output: Path, *, deployment: str, run_package: str,
                 sessions: str = "sessions") -> dict[str, Any] | None:
    """The account saved in the deployment's ``output`` folder. None only for a deployment that
    never ran: no file, and no session on record in its ``sessions`` folder."""
    path = output / ACCOUNT_FILE
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        folder = output / sessions
        if folder.is_dir() and any(folder.iterdir()):
            raise AccountFileError("the file is missing, although the deployment has run before") from None
        return None
    except OSError as error:
        raise AccountFileError("the file can't be opened") from error
    try:
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise ValueError("not an object")
    except ValueError as error:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise AccountFileError("the file is incomplete or damaged") from error
    checksum = document.pop("checksum", None)
    if document.get("kind") != KIND:
        raise AccountFileError("the file isn't a saved account")
    old = document.get("version") == _BEFORE_RESULTS[0]
    if document.get("version") != VERSION and not old:
        raise AccountFileError("the file was saved by another version of SigmaRail")
    if checksum != _checksum(document) or set(document) != set(_BEFORE_RESULTS[1] if old else FIELDS):
        raise AccountFileError("the file is incomplete or damaged")
    if old:
        document.update(version=VERSION, results_seq=0, close_priced=None)
    if document["deployment"] != deployment:
        raise AccountFileError("the file belongs to another deployment")
    if document["run_package"] != run_package:
        raise AccountFileError("the file was saved for a different version of the strategy")
    return document


def held_tickers(account: Mapping[str, Any] | None) -> set[str]:
    """What the next session's file must have (ADR 0099 rule 4): each ticker held, and each with
    an order that can still fill. A new account has neither."""
    if account is None:
        return set()
    return ({h["ticker"] for h in account["holdings"]}
            | {o["symbol"] for o in account["orders"] if is_open(o)})


def lean_cash(account: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The settled cash, as LEAN's ``live-cash-balance``. LEAN has no setting for the rest: the
    engine puts it back itself."""
    return [{"Amount": account["cash"], "Currency": "USD"}]


def lean_holdings(account: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The shares held, as LEAN's ``live-holdings``, in its own short names (average price, quantity
    and market price; test_v3_lean_paper_broker.py proves them). LEAN gives the security the
    market price; without one it refuses the security's orders."""
    return [{"symbol": {"value": h["ticker"], "id": h["lean_id"]}, "a": h["average_price"], "q": h["quantity"],
             "p": h["price"]} for h in account["holdings"]]


__all__ = ["ACCOUNT_FILE", "FIELDS", "KIND", "VERSION", "AccountFileError", "held_tickers", "lean_cash",
           "lean_holdings", "read_account", "write_account"]
