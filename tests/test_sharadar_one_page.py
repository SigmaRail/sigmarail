"""Every Sharadar request fits in one page (#915).

The table API returns rows of one date in no fixed order, so paging with ``skip`` repeats some
rows and drops as many. A download asks for pieces small enough to come back in one page, splits
a piece that comes back full, and fails loudly when a piece cannot be split any further. These
tests run against a synthetic in-memory vendor that shuffles every answer and refuses ``skip``.
"""

from __future__ import annotations

import random
import re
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
    """Answers in CSV, as the client asks for; a null is an empty cell."""

    def __init__(self, status: int, rows=None, reason: str = "", columns=()):
        self.status_code = status
        self.reason = reason or {200: "OK", 400: "Bad Request"}.get(status, "")
        lines = [",".join(columns)] + [
            ",".join("" if row.get(c) is None else str(row[c]) for c in columns) for row in rows or []
        ]
        self.content = ("\r\n".join(lines) + "\r\n").encode() if columns else b""


def _vendor_key(value) -> str:
    """How the table API compares text (probed 2026-12-11): letters and digits only, any case.

    ``ticker.lt=F-PB`` keeps FCX and FAST, and ``ticker.gte=fcx`` keeps FCX: the API sorts
    ``F-PB`` as ``FPB``. ISO dates keep their order under it.
    """
    return re.sub(r"[^0-9A-Za-z]", "", str(value)).upper()


class FakeVendor:
    """Serves synthetic rows filtered like the table API: ``<field>.gte``/``.lte``/``.lt``,
    compared as the API does (``_vendor_key``), and ``ticker`` (comma-separated); answers at
    most ``limit`` rows, in a shuffled order."""

    def __init__(self, rows):
        self.rows = rows
        self.requests: list[dict] = []
        self.answers: list[int] = []
        self._rng = random.Random(915)
        self.columns = list(dict.fromkeys(key for row in rows for key in row))

    def __call__(self, url, params=None, timeout=None, **kwargs):
        params = dict(params or {})
        self.requests.append(params)
        if "skip" in params or "offset" in params:
            return _Response(400)
        matched = []
        for row in self.rows:
            keep = True
            for key, value in params.items():
                field = key.rpartition(".")[0]
                if key.rpartition(".")[2] in ("gte", "lte", "lt") and row.get(field) is None:
                    keep = False  # a null is in no range
                elif key.endswith(".gte"):
                    keep &= _vendor_key(row[key[:-4]]) >= _vendor_key(value)
                elif key.endswith(".lte"):
                    keep &= _vendor_key(row[key[:-4]]) <= _vendor_key(value)
                elif key.endswith(".lt"):
                    keep &= _vendor_key(row[key[:-3]]) < _vendor_key(value)
                elif key == "ticker":
                    keep &= row["ticker"] in str(value).split(",")
            if keep:
                matched.append(row)
        self._rng.shuffle(matched)
        page = matched[: int(params["limit"])]
        self.answers.append(len(page))
        return _Response(200, page, columns=self.columns)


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

def test_a_table_without_a_trade_date_is_never_split_by_date(monkeypatch, tmp_path):
    # TICKERS has no trade date; a full piece of one stamped day is not split by a ``date``
    # filter it does not have.
    day = TODAY.isoformat()
    rows = [{"ticker": t, "lastupdated": day, "date": day} for t in _tickers(12)]
    vendor = FakeVendor(rows)
    with pytest.raises(SharadarDownloadError, match="fills a page"):
        _download(vendor, monkeypatch, tmp_path, table="TICKERS",
                  params={"lastupdated.gte": day, "lastupdated.lte": day})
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


# --- #926: split from the table's first date and the stamp; SF3 and its kin ---------------------

def test_a_stamped_day_is_cut_a_few_days_before_its_stamp_first(monkeypatch, tmp_path):
    # SEP stamped today: 4 recent trade days of 6 tickers, and two restated bars from 1999.
    recent = [TODAY - timedelta(days=i) for i in range(4)]
    rows = _prices(recent, _tickers(6), lastupdated=TODAY)
    rows += _prices([date(1999, 3, 1)], ["OLD1", "OLD2"], lastupdated=TODAY)
    vendor = FakeVendor(rows)
    day = TODAY.isoformat()
    n, out = _download(vendor, monkeypatch, tmp_path,
                       params={"lastupdated.gte": day, "lastupdated.lte": day})

    assert n == 26
    assert _keys(pd.read_csv(out)) == sorted((r["ticker"], r["date"]) for r in rows)
    cut = (TODAY - timedelta(days=sharadar_client.RECENT_TRADE_DAYS)).isoformat()
    old, new = vendor.requests[1], vendor.requests[2]
    assert old["date.gte"] == "1900-01-01" and old["date.lte"] < cut <= new["date.gte"]
    # The restatements come back in one request; only the recent days are split further.
    assert vendor.answers[1] == 2

    # Bisecting from 1900, as before #926, takes several times as many requests.
    monkeypatch.setattr(sharadar_client, "TABLE_FIRST_DATE", {})
    monkeypatch.setattr(sharadar_client, "RECENT_TRADE_DAYS", 60_000)  # cut before 1900: none
    from_1900 = FakeVendor(rows)
    assert _download(from_1900, monkeypatch, tmp_path,
                     params={"lastupdated.gte": day, "lastupdated.lte": day})[0] == 26
    assert len(vendor.requests) * 2 < len(from_1900.requests)


def test_a_trade_date_split_cuts_from_the_table_first_date_and_keeps_older_rows(monkeypatch, tmp_path):
    # ACTIONS asked for everything: no stamp, so the trade-date halving starts at the table's
    # first date. A row older than that date is still fetched, by the lowest piece.
    first = sharadar_client.TABLE_FIRST_DATE["ACTIONS"]
    days = [first + timedelta(days=400 * i) for i in range(6)]
    rows = _prices(days, _tickers(3)) + _prices([date(1960, 1, 4)], ["ANCIENT"])
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="ACTIONS")

    assert n == 19
    assert _keys(pd.read_csv(out)) == sorted((r["ticker"], r["date"]) for r in rows)
    first_cut = vendor.requests[1]
    assert first_cut["date.gte"] == "1900-01-01"
    assert first_cut["date.lte"] >= first.isoformat()


def test_a_full_quarter_of_sf3_is_split_into_ticker_ranges_with_no_skip(monkeypatch, tmp_path):
    # The nightly re-reads SF3's newest quarter (date.gte=<quarter-end>): one date, many rows.
    quarter = date(2026, 9, 30)
    tickers = _tickers(30)
    rows = [{"ticker": t, "investorid": f"INV{i}", "securitytype": "SHR", "date": quarter.isoformat(),
             "value": 1.0, "units": 1.0} for t in tickers for i in range(3)]
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="SF3",
                       params={"date.gte": quarter.isoformat()}, split_tickers=lambda: tickers)

    assert n == 90
    frame = pd.read_csv(out)
    assert sorted(zip(frame["ticker"], frame["investorid"])) == sorted(
        (r["ticker"], r["investorid"]) for r in rows)
    assert all("skip" not in p for p in vendor.requests)
    assert any("ticker.lt" in p or "ticker.gte" in p for p in vendor.requests)


def test_ticker_ranges_split_where_the_api_sorts_a_punctuated_ticker(monkeypatch, tmp_path):
    # 2026-12-11: the range [F, F-PB) came back full. Sorted by character code no stored ticker
    # lies inside it, but the API sorts F-PB as FPB, so FA... to FP... fall inside: the range
    # must split there, not fail.
    quarter = date(2026, 9, 30).isoformat()
    tickers = ["F", "FANG", "FAST", "FBND", "FCX", "FDX", "FIX", "F-PB", "F-PC", "G"]
    rows = [{"ticker": t, "investorid": f"INV{i}", "date": quarter, "value": 1.0}
            for t in tickers for i in range(3)]
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="SF3",
                       params={"date.gte": quarter, "date.lte": quarter, "ticker.gte": "F", "ticker.lt": "F-PB"},
                       page_limit=4, split_tickers=lambda: tickers)

    inside = ["F", "FANG", "FAST", "FBND", "FCX", "FDX", "FIX"]
    assert n == 3 * len(inside)
    frame = pd.read_csv(out)
    assert sorted(zip(frame["ticker"], frame["investorid"])) == sorted(
        (r["ticker"], r["investorid"]) for r in rows if r["ticker"] in inside)


def test_one_ticker_whose_holders_fill_a_page_is_split_by_investor(monkeypatch, tmp_path):
    # One ticker with more holders in a quarter than a page holds: the ticker can't narrow, so
    # its holders split by investorid range, which the API filters (probed 2026-12-11).
    quarter = date(2026, 9, 30).isoformat()
    investors = [f"{c}{i}" for c in "0AMZ" for i in range(4)] + ["10ELMS", "VANGUARD", "Z-ETA"]
    rows = [{"ticker": "F", "investorid": inv, "securitytype": "SHR", "date": quarter, "value": 1.0}
            for inv in investors]
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="SF3",
                       params={"date.gte": quarter, "date.lte": quarter, "ticker": "F"},
                       page_limit=4, split_tickers=lambda: ["F", "G"])

    assert n == len(investors)
    frame = pd.read_csv(out)
    assert sorted(frame["investorid"]) == sorted(investors)
    assert any("investorid.lt" in p for p in vendor.requests)


def test_an_open_investorid_piece_is_never_halved_as_a_date(monkeypatch, tmp_path):
    # An upper investorid piece has only investorid.gte. Python reads eight digits as a date,
    # so halving it as a date range left out ids between two days, such as 202609125.
    quarter = date(2026, 9, 30).isoformat()
    investors = ["20260700", "20260800", "20260912", "202609125", "20260913", "20261000"]
    rows = [{"ticker": "F", "investorid": inv, "date": quarter, "value": 1.0} for inv in investors]
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="SF3",
                       params={"date.gte": quarter, "date.lte": quarter, "ticker": "F",
                               "investorid.gte": "20260615"},
                       page_limit=4, split_tickers=lambda: ["F"])

    assert n == len(investors)
    assert sorted(pd.read_csv(out, dtype={"investorid": str})["investorid"]) == sorted(investors)
    assert not any(k.startswith("investorid.l") and "-" in str(v) for p in vendor.requests for k, v in p.items())


def test_holders_with_no_investorid_stop_the_split_instead_of_falling_out(monkeypatch, tmp_path):
    # A range filter keeps no null, so an investorid split would drop a row with none: the
    # download fails loudly instead of loading without it.
    quarter = date(2026, 9, 30).isoformat()
    rows = [{"ticker": "F", "investorid": inv, "date": quarter, "value": 1.0}
            for inv in ["A1", "M1", "Z1", None]]
    vendor = FakeVendor(rows)
    with pytest.raises(SharadarDownloadError, match="no investorid"):
        _download(vendor, monkeypatch, tmp_path, table="SF3",
                  params={"date.gte": quarter, "date.lte": quarter, "ticker": "F"},
                  page_limit=4, split_tickers=lambda: ["F"])


def test_tickers_that_sort_alike_or_differ_only_in_case_each_come_back_once(monkeypatch, tmp_path):
    # BRK.A and BRKA sort alike to the API, and it ignores case: every ticker's rows come back
    # exactly once, whichever piece holds them.
    quarter = date(2026, 9, 30).isoformat()
    tickers = ["BRK.A", "BRKA", "brk.b", "BRK-C", "Brkd", "BRL", "bz"]
    rows = [{"ticker": t, "investorid": f"INV{i}", "date": quarter, "value": 1.0}
            for t in tickers for i in range(2)]
    vendor = FakeVendor(rows)
    n, out = _download(vendor, monkeypatch, tmp_path, table="SF3",
                       params={"date.gte": quarter, "date.lte": quarter},
                       page_limit=3, split_tickers=lambda: tickers)

    assert n == len(rows)
    frame = pd.read_csv(out)
    assert sorted(zip(frame["ticker"], frame["investorid"])) == sorted(
        (r["ticker"], r["investorid"]) for r in rows)


def test_holders_sharing_a_prefix_longer_than_a_split_point_fail_loudly(monkeypatch, tmp_path):
    # No split point of at most MAX_TEXT_SPLIT_LENGTH characters separates these ids, so the
    # piece cannot split: it fails, never loads a truncated page.
    quarter = date(2026, 9, 30).isoformat()
    prefix = "A" * (sharadar_client.MAX_TEXT_SPLIT_LENGTH + 1)
    rows = [{"ticker": "F", "investorid": f"{prefix}{i}", "date": quarter, "value": 1.0} for i in range(5)]
    vendor = FakeVendor(rows)
    with pytest.raises(SharadarDownloadError, match="cannot be split further"):
        _download(vendor, monkeypatch, tmp_path, table="SF3",
                  params={"date.gte": quarter, "date.lte": quarter, "ticker": "F"},
                  page_limit=4, split_tickers=lambda: ["F"])


def test_a_full_quarter_of_a_table_without_tickers_fails_at_once(monkeypatch, tmp_path):
    # SF3B has no ticker column and the API ignores a ticker filter, so a ticker-range split
    # would only fetch the same full page again: it fails loudly instead, never truncated.
    quarter = date(2026, 9, 30).isoformat()
    rows = [{"investorid": f"INV{i:03d}", "date": quarter, "shrholdings": 1} for i in range(12)]
    vendor = FakeVendor(rows)
    with pytest.raises(SharadarDownloadError, match="fills a page"):
        _download(vendor, monkeypatch, tmp_path, table="SF3B",
                  params={"date.gte": quarter, "date.lte": quarter}, split_tickers=lambda: _tickers(8))
    assert len(vendor.requests) == 1
    assert not any(k.startswith("ticker") for p in vendor.requests for k in p)
