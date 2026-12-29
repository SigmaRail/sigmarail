"""Alpaca's list of stock splits, for the morning of a paper session (ADR 0150 rule 3, #1581).

The runner asks; the engine only reads the file (:mod:`sigmarail_lab.v3.morning_splits`). Every US
split in the range is asked for, not only the tickers held, because the tickers a decision may
buy aren't known yet. A page that fails, or a record that doesn't say which ticker it is for, makes
the whole list unreadable, since a missing split looks like a change in price. A split whose ticker
is known but whose rates or day can't be read, or that has another of the same day beside it with
other rates, makes only that ticker unreadable. A record that took effect outside the range is
never read further than its day.

Stock dividends and unit splits also change a holding. They are asked for so that the ticker can
stop trading; they aren't applied. Cash dividends come from the evening's data file.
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
from sigmarail_lab.v3.morning_splits import (
    BAD_FIGURES,
    STOCK_DIVIDEND,
    TWO_SPLITS,
    UNIT_SPLIT,
    ListedSplit,
    MorningList,
    UnappliedAction,
    UnreadableSplit,
)

URL = "https://data.alpaca.markets/v1/corporate-actions"
#: The types asked for, and the answer's list of each.
TYPES = {"forward_split": "forward_splits", "reverse_split": "reverse_splits", "unit_split": "unit_splits",
         "stock_dividend": "stock_dividends"}
#: The lists whose records aren't applied. A unit split names its ticker and day in its own fields.
NOT_APPLIED = {"unit_splits": UNIT_SPLIT, "stock_dividends": STOCK_DIVIDEND}
SYMBOL_FIELD, DAY_FIELD = {"unit_splits": "old_symbol"}, {"unit_splits": "effective_date"}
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


def splits_between(since: date, through: date, keys: Keys, *, fetch: Fetch = _urlopen) -> MorningList:
    """Every US split, stock dividend and unit split that took effect from ``since`` through
    ``through``. Empty when there was none; :class:`SplitsUnreadable` when that can't be known."""
    query = {"types": ",".join(TYPES), "start": (since - PROCESSED_WITHIN).isoformat(),
             "end": (through + PROCESSED_WITHIN).isoformat(), "limit": str(PAGE_LIMIT), "sort": "asc"}
    splits: dict[tuple[str, date], ListedSplit] = {}
    unreadable: set[UnreadableSplit] = set()
    unapplied: set[UnappliedAction] = set()
    token: str | None = None
    for _ in range(MAX_PAGES):
        page = {**query, "page_token": token} if token else query
        answer = _get(f"{URL}?{urllib.parse.urlencode(page)}", keys, fetch)
        for name in TYPES.values():
            for raw in _records(answer, name):
                day = _day(raw, DAY_FIELD.get(name, "ex_date"))
                if day is not None and not since <= day <= through:
                    continue
                ticker = raw.get(SYMBOL_FIELD.get(name, "symbol"))
                if not isinstance(ticker, str) or not ticker:
                    raise SplitsUnreadable("Alpaca's list has a record that doesn't say which ticker it is for")
                if day is None:
                    unreadable.add(UnreadableSplit(ticker, None, BAD_FIGURES))
                elif name in NOT_APPLIED:
                    unapplied.add(UnappliedAction(day, ticker, NOT_APPLIED[name]))
                elif (split := _split(raw, ticker, day)) is None:
                    unreadable.add(UnreadableSplit(ticker, day, BAD_FIGURES))
                # Listed twice with the same rates is one split, never two.
                elif splits.setdefault((ticker, day), split) != split:
                    unreadable.add(UnreadableSplit(ticker, day, TWO_SPLITS))
        token = answer.get("next_page_token")
        if not token:
            return MorningList(
                tuple(sorted(splits.values())),
                tuple(sorted(unreadable, key=lambda u: (u.ticker, u.ex_date or date.max, u.reason))),
                tuple(sorted(unapplied)))
    raise SplitsUnreadable(f"Alpaca's list of splits didn't end after {MAX_PAGES} pages")


def _records(answer: Mapping[str, Any], name: str) -> list[Mapping[str, Any]]:
    records = answer["corporate_actions"].get(name) or []
    if not isinstance(records, list) or not all(isinstance(raw, dict) for raw in records):
        raise SplitsUnreadable("Alpaca's answer to the request for splits has a list that can't be read")
    return records


def _day(raw: Mapping[str, Any], field: str) -> date | None:
    try:
        return date.fromisoformat(raw[field])
    except (KeyError, TypeError, ValueError):
        return None


def _split(raw: Mapping[str, Any], ticker: str, day: date) -> ListedSplit | None:
    try:
        return ListedSplit(day, ticker, float(raw["new_rate"]), float(raw["old_rate"]))
    except (KeyError, TypeError, ValueError):
        return None


__all__ = ["PROCESSED_WITHIN", "TYPES", "URL", "SplitsUnreadable", "splits_between"]
