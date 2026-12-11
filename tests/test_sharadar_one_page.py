"""Every Sharadar request fits in one page (#915).

The table API returns rows of one date in no fixed order, so paging with ``skip`` repeats some
rows and drops as many. A download asks for pieces small enough to come back in one page, splits
a piece that comes back full, and fails loudly when a piece cannot be split any further. These
tests run against a synthetic in-memory vendor that shuffles every answer and refuses ``skip``.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

import pandas as pd
import pytest

from sigmarail import sharadar_client
from sigmarail.sharadar_client import (
    SharadarDownloadError,
    download_table_with_pagination,
)

BASE = "https://api.sharadar.com/v1.0"
TODAY = date(2026, 12, 10)


class _Response:
    def __init__(self, status: int, rows=None, reason: str = ""):
        self.status_code = status
        self.reason = reason or {200: "OK", 400: "Bad Request"}.get(status, "")
        self._rows = rows or []

    def json(self):
        return {"data": self._rows}


class FakeVendor:
    """Serves synthetic rows filtered like the table API: ``<field>.gte``/``.lte``, ``ticker``
    (comma-separated); answers at most ``limit`` rows, in a shuffled order."""

    def __init__(self, rows):
        self.rows = rows
        self.requests: list[dict] = []
        self.answers: list[int] = []
        self._rng = random.Random(915)

    def __call__(self, url, params=None, timeout=None, **kwargs):
        params = dict(params or {})
        self.requests.append(params)
        if "skip" in params or "offset" in params:
            return _Response(400)
        matched = []
        for row in self.rows:
            keep = True
            for key, value in params.items():
                if key.endswith(".gte"):
                    keep &= str(row[key[:-4]]) >= str(value)
                elif key.endswith(".lte"):
                    keep &= str(row[key[:-4]]) <= str(value)
                elif key.endswith(".lt"):
                    keep &= str(row[key[:-3]]) < str(value)
                elif key == "ticker":
                    keep &= row["ticker"] in str(value).split(",")
            if keep:
                matched.append(row)
        self._rng.shuffle(matched)
        page = matched[: int(params["limit"])]
        self.answers.append(len(page))
        return _Response(200, page)


def _prices(days, tickers, *, lastupdated=None):
    rows = []
    for day in days:
        for ticker in tickers:
            rows.append({"ticker": ticker, "date": day.isoformat(),
                         "lastupdated": (lastupdated or day).isoformat(), "close": 1.0})
    return rows


def _tickers(n):
    return [f"T{i:03d}" for i in range(n)]


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(sharadar_client, "_today", lambda: TODAY)
    monkeypatch.setattr(sharadar_client.time, "sleep", lambda _s: None)


def _download(vendor, monkeypatch, tmp_path, table="SEP", params=None, page_limit=10, split_tickers=None):
    monkeypatch.setattr(sharadar_client.requests, "get", vendor)
    out = tmp_path / f"{table}.csv"
    extra = {"split_tickers": split_tickers} if split_tickers is not None else {}
    n = download_table_with_pagination(table, out, api_key="secret-key", params=params or {},
                                       base_url=BASE, page_limit=page_limit, **extra)
    return n, out


def _keys(frame):
    return sorted(zip(frame["ticker"], frame["date"].astype(str)))


def test_a_range_that_fills_a_page_is_split_by_day_and_never_paged_with_skip(monkeypatch, tmp_path):
    # The nightly asks lastupdated.gte=<watermark day>: two days of 8 tickers is 16 rows, more
    # than one page of 10. Each day alone fits.
    days = [TODAY - timedelta(days=1), TODAY]
    rows = _prices(days, _tickers(8))
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, params={"lastupdated.gte": days[0].isoformat()})

    assert n == 16
    frame = pd.read_csv(out)
    assert _keys(frame) == sorted((r["ticker"], r["date"]) for r in rows)
    assert all("skip" not in p for p in vendor.requests)
    # The first answer was full and is thrown away; each piece after it came back short.
    assert vendor.answers[0] == 10 and all(size < 10 for size in vendor.answers[1:])


def test_the_last_piece_stays_open_above_so_rows_stamped_after_today_are_kept(monkeypatch, tmp_path):
    # A vendor ahead of this host's clock stamps tomorrow; the split must not cap the range at today.
    days = [TODAY - timedelta(days=1), TODAY, TODAY + timedelta(days=1)]
    rows = _prices(days, _tickers(6))
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, params={"lastupdated.gte": days[0].isoformat()})

    assert n == 18
    assert _keys(pd.read_csv(out)) == sorted((r["ticker"], r["date"]) for r in rows)


def test_one_day_that_still_fills_a_page_is_split_by_trade_date(monkeypatch, tmp_path):
    # One lastupdated day restates four trade dates of 6 tickers: 24 rows on one day.
    trade_days = [date(2026, 12, 1) + timedelta(days=i) for i in range(4)]
    rows = _prices(trade_days, _tickers(6), lastupdated=TODAY)
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path,
                       params={"lastupdated.gte": TODAY.isoformat(), "lastupdated.lte": TODAY.isoformat()})

    assert n == 24
    assert _keys(pd.read_csv(out)) == sorted((r["ticker"], r["date"]) for r in rows)
    assert any("date.lte" in p or "date.gte" in p for p in vendor.requests)
    # Every split piece keeps the caller's own lastupdated filter.
    assert all(p["lastupdated.gte"] == p["lastupdated.lte"] == TODAY.isoformat() for p in vendor.requests)


def test_a_ticker_list_that_fills_a_page_is_split_into_ticker_batches(monkeypatch, tmp_path):
    tickers = _tickers(6)
    rows = _prices([TODAY - timedelta(days=1), TODAY], tickers)
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="TICKERS",
                       params={"ticker": ",".join(tickers)})

    assert n == 12
    assert _keys(pd.read_csv(out)) == sorted((r["ticker"], r["date"]) for r in rows)
    batches = [p["ticker"].split(",") for p in vendor.requests[1:]]
    assert all(len(b) < len(tickers) for b in batches)


def test_a_piece_that_cannot_be_split_further_fails_loudly(monkeypatch, tmp_path):
    # TICKERS has no trade date: one lastupdated day of 12 rows cannot be made smaller.
    rows = [{"table": "SEP", "ticker": t, "date": TODAY.isoformat(), "lastupdated": TODAY.isoformat()}
            for t in _tickers(12)]
    vendor = FakeVendor(rows)
    stale = tmp_path / "TICKERS.csv"
    stale.write_text("ticker\nOLD\n", encoding="utf-8")
    with pytest.raises(SharadarDownloadError, match="fills a page") as failure:
        _download(vendor, monkeypatch, tmp_path, table="TICKERS",
                  params={"table": "stocks", "lastupdated.gte": TODAY.isoformat(),
                          "lastupdated.lte": TODAY.isoformat()})
    assert "secret-key" not in str(failure.value)
    assert not stale.exists()
    assert all("skip" not in p for p in vendor.requests)


def test_a_caller_cannot_ask_for_skip_paging(monkeypatch, tmp_path):
    vendor = FakeVendor(_prices([TODAY], _tickers(2)))
    with pytest.raises(ValueError, match="skip"):
        _download(vendor, monkeypatch, tmp_path, params={"skip": 10000})
    assert vendor.requests == []


def test_a_refused_request_fails_loudly(monkeypatch, tmp_path):
    def refuse(url, params=None, timeout=None, **kwargs):
        return _Response(400)

    with pytest.raises(SharadarDownloadError, match="HTTP 400"):
        _download(refuse, monkeypatch, tmp_path, params={"lastupdated.gte": TODAY.isoformat()})


def test_a_download_needing_too_many_requests_stops_loudly(monkeypatch, tmp_path):
    monkeypatch.setattr(sharadar_client, "MAX_REQUESTS_PER_DOWNLOAD", 5)
    days = [TODAY - timedelta(days=i) for i in range(10)]
    vendor = FakeVendor(_prices(days, _tickers(8)))
    with pytest.raises(SharadarDownloadError, match="requests"):
        _download(vendor, monkeypatch, tmp_path, params={"lastupdated.gte": days[-1].isoformat()})
    assert len(vendor.requests) == 5


def test_a_download_that_fits_in_one_page_makes_one_request(monkeypatch, tmp_path):
    vendor = FakeVendor(_prices([TODAY], _tickers(4)))
    n, _ = _download(vendor, monkeypatch, tmp_path, params={"lastupdated.gte": TODAY.isoformat()})
    assert n == 4 and len(vendor.requests) == 1


# --- review follow-ups (#921) ---------------------------------------------------------------------

def test_a_table_without_a_known_trade_date_is_never_split_by_date(monkeypatch, tmp_path):
    # SF3 and its kin serve no rows to this subscription, so their trade-date column is not
    # known; a full piece of one is not split by a ``date`` filter it may not have.
    day = TODAY.isoformat()
    rows = [{"ticker": t, "calendardate": day, "date": day} for t in _tickers(12)]
    vendor = FakeVendor(rows)
    with pytest.raises(SharadarDownloadError, match="fills a page"):
        _download(vendor, monkeypatch, tmp_path, table="SF3A",
                  params={"calendardate.gte": day, "calendardate.lte": day})
    assert not any(k == "date" or k.startswith("date.") for p in vendor.requests for k in p)


def test_one_trade_date_that_still_fills_a_page_is_split_into_ticker_ranges(monkeypatch, tmp_path):
    # METRICS on 2026-12-08: 12,264 rows stamped that day for that one trade date. The split
    # points come from the stored ticker list; the pieces are ranges, so a ticker the list does
    # not know yet (a new listing) is still fetched.
    tickers = _tickers(24)
    rows = _prices([TODAY], tickers + ["ZNEW"])
    vendor = FakeVendor(rows)
    calls = []

    def known():
        calls.append(1)
        return list(reversed(tickers[::3]))  # any subset, in any order, gives split points

    day = TODAY.isoformat()
    n, out = _download(vendor, monkeypatch, tmp_path, table="METRICS",
                       params={"lastupdated.gte": day, "lastupdated.lte": day}, split_tickers=known)

    assert n == 25
    assert _keys(pd.read_csv(out)) == sorted((r["ticker"], r["date"]) for r in rows)
    assert calls == [1]  # read once per download
    assert any("ticker.lt" in p or "ticker.gte" in p for p in vendor.requests)
    assert all("skip" not in p for p in vendor.requests)


def test_without_a_ticker_list_a_full_single_trade_date_still_fails_loudly(monkeypatch, tmp_path):
    rows = _prices([TODAY], _tickers(12))
    vendor = FakeVendor(rows)
    day = TODAY.isoformat()
    with pytest.raises(SharadarDownloadError, match="fills a page"):
        _download(vendor, monkeypatch, tmp_path, table="METRICS",
                  params={"lastupdated.gte": day, "lastupdated.lte": day})
