"""Alpaca's list of stock splits, for the morning of a paper session (ADR 0150 rule 3, #1581).

The runner asks; the engine only reads the file (:mod:`sigmarail_lab.v3.morning_splits`). Every US
split in the range is asked for, not only the tickers held, because the tickers a decision may
buy aren't known yet. The answer is used whole or not at all: a page that fails, or a split that
can't be read, makes the whole list unreadable, since a missing split looks like a change in price.

Only forward and reverse splits are asked for. Dividends come from the evening's data file.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from sigmarail_lab.live.alpaca import Keys, _urlopen
from sigmarail_lab.live.minute_prices import Fetch
from sigmarail_lab.v3.morning_splits import ListedSplit

URL = "https://data.alpaca.markets/v1/corporate-actions"
#: The types asked for, and the answer's list of each.
TYPES = {"forward_split": "forward_splits", "reverse_split": "reverse_splits"}
#: Alpaca's range is by the day it processes a split, not the day the split takes effect, so the
#: request reaches this far on both sides. The splits kept are chosen by the day they take effect.
PROCESSED_WITHIN = timedelta(days=7)
PAGE_LIMIT = 1000
#: More pages than any range asked for has: past it the answer isn't trusted to end.
MAX_PAGES = 50
REQUEST_TIMEOUT = 15.0


class SplitsUnreadable(RuntimeError):
    """The list couldn't be read whole. The message never quotes the request's error, which can hold a key."""


def _get(url: str, keys: Keys, fetch: Fetch) -> Mapping[str, Any]:
    request = urllib.request.Request(url, headers={
        "APCA-API-KEY-ID": keys.key_id, "APCA-API-SECRET-KEY": keys.secret_key, "Accept": "application/json"})
    try:
        answer = fetch(request, REQUEST_TIMEOUT)
    except urllib.error.HTTPError as exc:
        raise SplitsUnreadable(f"Alpaca answered the request for splits with HTTP {exc.code}") from None
    except json.JSONDecodeError:
        raise SplitsUnreadable("Alpaca's answer to the request for splits couldn't be read") from None
    except Exception as exc:  # whatever failed, the list is unread
        raise SplitsUnreadable(f"The request to Alpaca for splits failed ({type(exc).__name__})") from None
    if not isinstance(answer, dict) or not isinstance(answer.get("corporate_actions"), dict):
        raise SplitsUnreadable("Alpaca's answer to the request for splits has no list of them")
    return answer


def splits_between(since: date, through: date, keys: Keys, *, fetch: Fetch = _urlopen) -> tuple[ListedSplit, ...]:
    """Every US split that took effect from ``since`` through ``through``. Empty when there was
    none; :class:`SplitsUnreadable` when that can't be known."""
    query = {"types": ",".join(TYPES), "start": (since - PROCESSED_WITHIN).isoformat(),
             "end": (through + PROCESSED_WITHIN).isoformat(), "limit": str(PAGE_LIMIT), "sort": "asc"}
    found: dict[tuple[str, date], ListedSplit] = {}
    token: str | None = None
    for _ in range(MAX_PAGES):
        page = {**query, "page_token": token} if token else query
        answer = _get(f"{URL}?{urllib.parse.urlencode(page)}", keys, fetch)
        for name in TYPES.values():
            for raw in answer["corporate_actions"].get(name) or ():
                split = _split(raw)
                if not since <= split.ex_date <= through:
                    continue
                # Listed twice with the same rates is one split, never two.
                if found.setdefault((split.ticker, split.ex_date), split) != split:
                    raise SplitsUnreadable(f"Alpaca lists two different splits of {split.ticker} on {split.ex_date}")
        token = answer.get("next_page_token")
        if not token:
            return tuple(sorted(found.values()))
    raise SplitsUnreadable(f"Alpaca's list of splits didn't end after {MAX_PAGES} pages")


def _split(raw: Any) -> ListedSplit:
    try:
        return ListedSplit(date.fromisoformat(raw["ex_date"]), str(raw["symbol"]), float(raw["new_rate"]),
                           float(raw["old_rate"]))
    except (KeyError, TypeError, ValueError):
        raise SplitsUnreadable("Alpaca's list has a split that can't be read") from None


__all__ = ["PROCESSED_WITHIN", "TYPES", "URL", "SplitsUnreadable", "splits_between"]
