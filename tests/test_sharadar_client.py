"""Unit tests for Sharadar retail client helpers."""

from unittest.mock import MagicMock, patch

import pytest
import requests

import pandas as pd

from sigmarail.config import normalize_sharadar_base_url
from sigmarail import sharadar_client
from sigmarail.sharadar_client import SharadarDownloadError, api_table_name, download_table_with_pagination


def test_normalize_sharadar_base_url_rewrites_v2():
    assert normalize_sharadar_base_url("https://api.sharadar.com/v2") == (
        "https://api.sharadar.com/v1.0"
    )
    assert normalize_sharadar_base_url("https://api.sharadar.com/v1.0/") == (
        "https://api.sharadar.com/v1.0"
    )


def test_api_table_name_normalizes_internal_codes():
    assert api_table_name("SHARADAR/SEP") == "SEP"
    assert api_table_name("SFP") == "SFP"
    assert api_table_name("TICKERS") == "TICKERS"


@patch("sigmarail.sharadar_client.requests.get")
def test_download_pagination_writes_retail_rows_unchanged(mock_get, tmp_path):
    page1 = MagicMock()
    page1.raise_for_status = MagicMock()
    page1.status_code = 200
    page1.json.return_value = {
        "count": 2,
        "data": [
            {
                "ticker": "AAPL",
                "date": "2026-08-01",
                "open": 1.0,
                "high": 1.0,
                "low": 1.0,
                "close": 1.0,
                "volume": 10,
                "closeadj": 1.0,
                "closeunadj": 1.0,
                "lastupdated": "2026-08-01",
            },
            {
                "ticker": "AAPL",
                "date": "2026-08-02",
                "open": 2.0,
                "high": 2.0,
                "low": 2.0,
                "close": 2.0,
                "volume": 20,
                "closeadj": 2.0,
                "closeunadj": 2.0,
                "lastupdated": "2026-08-02",
            },
        ],
    }
    mock_get.side_effect = [page1]

    out = tmp_path / "SHARADAR_SEP.csv"
    n = download_table_with_pagination(
        "SEP",
        out,
        api_key="test-key",
        params={"lastupdated.gte": "2026-08-01"},
        base_url="https://api.sharadar.com/v1.0",
        page_limit=10,
    )
    assert n == 2
    assert mock_get.call_count == 1
    assert "skip" not in mock_get.call_args_list[0].kwargs["params"]
    df = pd.read_csv(out)
    assert len(df) == 2
    assert df.iloc[0]["ticker"] == "AAPL"
    called_url = mock_get.call_args_list[0][0][0]
    assert called_url == "https://api.sharadar.com/v1.0/data/SEP"
    assert "data.nasdaq.com" not in called_url


@patch("sigmarail.sharadar_client.requests.get")
def test_download_tickers_preserves_source_table_identity(mock_get, tmp_path):
    page1 = MagicMock()
    page1.raise_for_status = MagicMock()
    page1.status_code = 200
    page1.json.return_value = {
        "count": 1,
        "data": [
            {
                "table": "SEP",
                "permaticker": "1",
                "ticker": "AAPL",
                "name": "Apple",
                "figi": "BBG000",
            }
        ],
    }
    mock_get.side_effect = [page1]

    out = tmp_path / "SHARADAR_TICKERS.csv"
    n = download_table_with_pagination(
        "TICKERS",
        out,
        api_key="test-key",
        params={"table": "stocks"},
        base_url="https://api.sharadar.com/v1.0",
    )
    assert n == 1
    df = pd.read_csv(out)
    assert df.iloc[0]["table"] == "SEP"
    assert "figi" in df.columns


# --- retries on transient vendor failures (#542) -------------------------------------------------

class _Response:
    """A stubbed HTTP response: status, reason and one JSON page."""

    def __init__(self, status: int, rows=None, reason: str = ""):
        self.status_code = status
        self.reason = reason or {200: "OK", 503: "Service Unavailable", 401: "Unauthorized"}.get(status, "")
        self._rows = rows or []

    def json(self):
        return {"data": self._rows}


ROW = {"ticker": "AAPL", "date": "2026-12-04", "close": 1.0}


@pytest.fixture
def no_wait(monkeypatch):
    """Record the backoff sleeps instead of sleeping; the clock advances by each sleep."""
    slept: list[float] = []
    now = [0.0]

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(sharadar_client, "_sleep", sleep)
    monkeypatch.setattr(sharadar_client, "_clock", lambda: now[0])
    return slept


def _download(tmp_path, page_limit=10):
    return download_table_with_pagination(
        "SEP", tmp_path / "SEP.csv", api_key="secret-key", params={"lastupdated.gte": "2026-12-04"},
        base_url="https://api.sharadar.com/v1.0", page_limit=page_limit,
    )


@patch("sigmarail.sharadar_client.requests.get")
def test_a_503_then_success_retries_the_same_request(mock_get, tmp_path, no_wait):
    mock_get.side_effect = [_Response(503), _Response(503), _Response(200, [ROW, ROW])]
    assert _download(tmp_path) == 2
    sent = [call.kwargs["params"] for call in mock_get.call_args_list]
    assert len(sent) == 3 and all(p == sent[0] for p in sent) and "skip" not in sent[0]
    assert no_wait == [2.0, 4.0]


@patch("sigmarail.sharadar_client.requests.get")
def test_a_connection_error_is_retried(mock_get, tmp_path, no_wait):
    mock_get.side_effect = [requests.ConnectionError("reset"), requests.Timeout("slow"),
                            _Response(200, [ROW])]
    assert _download(tmp_path) == 1
    assert no_wait == [2.0, 4.0]


@patch("sigmarail.sharadar_client.requests.get")
def test_a_persistent_503_fails_after_bounded_attempts_without_the_key(mock_get, tmp_path, no_wait, caplog):
    mock_get.return_value = _Response(503)
    with pytest.raises(SharadarDownloadError) as failure:
        _download(tmp_path)
    assert mock_get.call_count == sharadar_client.RETRY_ATTEMPTS == 5
    assert no_wait == [2.0, 4.0, 8.0, 16.0]
    assert "after 5 attempt(s): HTTP 503 Service Unavailable" in str(failure.value)
    assert "secret-key" not in str(failure.value)
    assert "secret-key" not in caplog.text
    assert any(r.levelname == "ERROR" and "failed after 5" in r.getMessage() for r in caplog.records)


@patch("sigmarail.sharadar_client.requests.get")
def test_the_time_budget_stops_retries_before_the_attempt_limit(mock_get, tmp_path, no_wait, monkeypatch):
    monkeypatch.setattr(sharadar_client, "RETRY_BUDGET_SECONDS", 10.0)
    mock_get.return_value = _Response(503)
    with pytest.raises(SharadarDownloadError, match="after 3 attempt"):
        _download(tmp_path)
    assert no_wait == [2.0, 4.0]  # the next 8 s sleep would pass the 10 s budget


@patch("sigmarail.sharadar_client.requests.get")
def test_a_client_error_is_not_retried(mock_get, tmp_path, no_wait):
    mock_get.return_value = _Response(401)
    with pytest.raises(SharadarDownloadError, match="HTTP 401 Unauthorized"):
        _download(tmp_path)
    assert mock_get.call_count == 1 and no_wait == []


@patch("sigmarail.sharadar_client.requests.get")
def test_the_bulk_zip_download_retries_too(mock_get, tmp_path, no_wait):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("SEP.csv", "ticker,date,close\nAAPL,2026-12-04,1.0\n")
    ok = _Response(200)
    ok.headers, ok.content = {"Content-Type": "application/zip"}, buf.getvalue()
    mock_get.side_effect = [requests.exceptions.ChunkedEncodingError("cut"), _Response(503), ok]
    n = download_table_with_pagination("SEP", tmp_path / "SEP.csv", api_key="secret-key",
                                       params={"years": 5}, base_url="https://api.sharadar.com/v1.0")
    assert n == 1 and no_wait == [2.0, 4.0]
    assert all(call.kwargs["allow_redirects"] for call in mock_get.call_args_list)


# --- follow-ups from the retry review (#562) -----------------------------------------------------

class _BadJson(_Response):
    def json(self):
        raise requests.exceptions.JSONDecodeError("Expecting value", "<html>", 0)


def _limited(retry_after: str) -> _Response:
    response = _Response(429, reason="Too Many Requests")
    response.headers = {"Retry-After": retry_after}
    return response


@patch("sigmarail.sharadar_client.requests.get")
def test_a_429_waits_as_long_as_retry_after_asks(mock_get, tmp_path, no_wait):
    mock_get.side_effect = [_limited("45"), _Response(200, [ROW])]
    assert _download(tmp_path) == 1
    assert no_wait == [45.0]


@patch("sigmarail.sharadar_client.requests.get")
def test_a_429_retry_after_is_capped_and_a_date_is_read(mock_get, tmp_path, no_wait):
    from email.utils import format_datetime
    from datetime import datetime, timedelta, timezone

    later = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=61), usegmt=True)
    naive = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=40)).replace("+0000", "-0000")
    mock_get.side_effect = [_limited("900"), _limited(later), _limited("soon"), _limited(naive),
                            _Response(200, [ROW])]
    assert _download(tmp_path) == 1
    assert no_wait[0] == sharadar_client.RETRY_AFTER_MAX_SECONDS == 120.0
    assert 55.0 <= no_wait[1] <= 61.0
    assert no_wait[2] == 8.0  # unreadable Retry-After: the plain backoff
    assert 34.0 <= no_wait[3] <= 40.0  # a "-0000" date is read as UTC


@patch("sigmarail.sharadar_client.requests.get")
def test_a_content_decoding_error_is_retried(mock_get, tmp_path, no_wait):
    mock_get.side_effect = [requests.exceptions.ContentDecodingError("bad gzip"),
                            _Response(200, [ROW])]
    assert _download(tmp_path) == 1
    assert no_wait == [2.0]


@patch("sigmarail.sharadar_client.requests.get")
def test_a_200_with_an_unreadable_body_is_retried_then_fails_without_the_key(mock_get, tmp_path, no_wait):
    mock_get.side_effect = [_BadJson(200), _Response(200, [ROW])]
    assert _download(tmp_path) == 1
    assert no_wait == [2.0]

    mock_get.side_effect = None
    mock_get.return_value = _BadJson(200)
    with pytest.raises(SharadarDownloadError, match="HTTP 200 with an unreadable body") as failure:
        _download(tmp_path)
    assert "secret-key" not in str(failure.value)


@patch("sigmarail.sharadar_client.requests.get")
def test_a_failed_download_removes_a_csv_left_by_an_earlier_run(mock_get, tmp_path, no_wait):
    stale = tmp_path / "SEP.csv"
    stale.write_text("ticker,date,close\nAAPL,2026-11-01,9.0\n", encoding="utf-8")
    mock_get.return_value = _Response(503)
    with pytest.raises(SharadarDownloadError):
        _download(tmp_path)
    assert not stale.exists()


def test_urllib3_request_logs_do_not_carry_the_key(caplog):
    import logging

    pool = logging.getLogger("urllib3.connectionpool")
    with caplog.at_level(logging.DEBUG, logger="urllib3.connectionpool"):
        pool.debug('%s://%s:%s "%s %s %s" %s %s', "https", "api.sharadar.com", 443, "GET",
                   "/v1.0/data/SEP?api_key=secret-key&format=json&limit=1", "HTTP/1.1", 200, None)
    assert "secret-key" not in caplog.text
    assert "api_key=***&format=json" in caplog.text


def test_read_vendor_csv_keeps_na_symbol_and_reads_only_empty_cells_as_missing(tmp_path):
    path = tmp_path / "sep.csv"
    path.write_text("ticker,date,close\nNA,2026-12-10,1.5\nNAN,2026-12-10,\nNULL,2026-12-10,2\n")

    df = sharadar_client.read_vendor_csv(path)

    assert df["ticker"].tolist() == ["NA", "NAN", "NULL"]
    assert pd.isna(df.loc[1, "close"])


@patch("sigmarail.sharadar_client._get")
def test_bulk_download_writes_na_ticker_back_as_na(mock_get, tmp_path):
    response = MagicMock()
    response.headers = {"Content-Type": "text/csv"}
    response.content = b"ticker,date,close\nNA,2026-12-10,1.5\n"
    response.text = response.content.decode()
    mock_get.return_value = response
    out = tmp_path / "sep.csv"

    download_table_with_pagination("SEP", out, "key", {"years": "5"}, base_url="https://api.example.test/v1.0")

    assert out.read_text().splitlines()[1].startswith("NA,")
