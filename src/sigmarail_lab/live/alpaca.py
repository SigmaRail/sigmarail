"""The paper broker account the runner reads, and its keys (ADR 0100 rules 4 and 5).

The keys are a file a person creates in a host directory outside the repository, mounted
into the runner only as a Compose secret: a JSON object from each paper account's profile id
to ``{"key_id", "secret_key"}``. They never go into the run package, the database, logs,
the session record or the repository; :class:`AlpacaPaper` keeps them out of its ``repr``.
"""

from __future__ import annotations

import json
import os
import stat
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

PAPER_API = "https://paper-api.alpaca.markets"
KEYS_FILE_ENV = "SIGMARAIL_PAPER_BROKER_KEYS"


class BrokerKeysError(RuntimeError):
    """The keys file is missing, readable by others, or has no keys for the account."""


@dataclass(frozen=True)
class Keys:
    key_id: str = field(repr=False)
    secret_key: str = field(repr=False)


def load_keys(profile_id: str, path: str | Path | None = None) -> Keys:
    keys_path = Path(path or os.environ.get(KEYS_FILE_ENV) or "")
    if not str(keys_path) or not keys_path.is_file():
        raise BrokerKeysError(f"no paper broker keys file at {keys_path or KEYS_FILE_ENV!r}")
    if keys_path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO) and not str(keys_path).startswith("/run/secrets/"):
        # A Compose secret is mounted read-only by Docker; a file on the host is the person's to lock.
        raise BrokerKeysError(f"{keys_path} is readable by others; make it mode 600")
    try:
        entry = json.loads(keys_path.read_text(encoding="utf-8"))[profile_id]
        return Keys(str(entry["key_id"]), str(entry["secret_key"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise BrokerKeysError(f"the keys file has no keys for paper account {profile_id!r}") from exc


Fetch = Callable[[urllib.request.Request], Any]


def _urlopen(request: urllib.request.Request) -> Any:
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - fixed https host
        body = response.read()
    return json.loads(body) if body else None


@dataclass
class AlpacaPaper:
    """Alpaca's paper trading API, for the runner's own reads and a liquidating stop."""

    keys: Keys = field(repr=False)
    base_url: str = PAPER_API
    fetch: Fetch = field(default=_urlopen, repr=False)

    def _call(self, method: str, path: str) -> Any:
        request = urllib.request.Request(self.base_url + path, method=method, headers={
            "APCA-API-KEY-ID": self.keys.key_id, "APCA-API-SECRET-KEY": self.keys.secret_key})
        return self.fetch(request)

    def clock(self) -> datetime:
        """The broker's clock (``/v2/clock``)."""
        return datetime.fromisoformat(str(self._call("GET", "/v2/clock")["timestamp"]).replace("Z", "+00:00"))

    def account(self) -> dict[str, Any]:
        return self._call("GET", "/v2/account")

    def cash_and_type(self) -> tuple[float, str]:
        """The account's cash, and ``cash`` or ``margin`` from its multiplier (ADR 0099 rule 5)."""
        account = self.account()
        return float(account["cash"]), ("cash" if str(account.get("multiplier", "1")) == "1" else "margin")

    def held_tickers(self) -> set[str]:
        """What the account holds or has an open order in: the capture's held rows (ADR 0099 rule 1)."""
        positions = self._call("GET", "/v2/positions") or []
        orders = self._call("GET", "/v2/orders?status=open&limit=500") or []
        return {str(p["symbol"]) for p in positions} | {str(o["symbol"]) for o in orders}

    def liquidate(self) -> None:
        """A ``stop_and_liquidate`` request: cancel the open orders and close every position."""
        self._call("DELETE", "/v2/positions?cancel_orders=true")


__all__ = ["AlpacaPaper", "BrokerKeysError", "KEYS_FILE_ENV", "Keys", "load_keys"]
