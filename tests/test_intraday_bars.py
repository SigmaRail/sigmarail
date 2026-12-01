from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from sigmarail import alpaca_bars, intraday_bars
from sigmarail import credentials as credential_store

UTC = timezone.utc
CREDENTIALS = {"api_key": "key-value", "api_secret": "secret-value"}


class Response:
    headers: dict[str, str] = {}

    def __init__(self, payload: object, status_code: int = 200) -> None:
        self.payload = payload
        self.status_code = status_code

    def json(self) -> object:
        return self.payload


class FakeClient:
    """Records inserts and answers the two queries the loader makes."""

    def __init__(self, *, logged: dict[str, set[str]] | None = None, stored: dict[date, list[str]] | None = None) -> None:
        self.logged = logged or {}
        self.stored = stored or {}
        self.inserts: list[tuple[str, list[tuple], list[str]]] = []
        self.commands: list[tuple[str, bytes]] = []

    def query(self, sql: str, parameters: dict | None = None) -> SimpleNamespace:
        parameters = parameters or {}
        if intraday_bars.LOG_TABLE in sql:
            return SimpleNamespace(result_rows=[(unit,) for unit in sorted(self.logged.get(parameters["source"], set()))])
        return SimpleNamespace(result_rows=[(symbol,) for symbol in self.stored.get(parameters["day"], [])])

    def insert(self, table: str, rows: list[tuple], column_names: list[str]) -> None:
        self.inserts.append((table, list(rows), column_names))

    def command(self, sql: str, data: bytes = b"", settings: dict | None = None) -> SimpleNamespace:
        self.commands.append((sql, data))
        return SimpleNamespace(written_rows=len(data))

    def rows(self, table: str) -> list[tuple]:
        return [row for name, rows, _ in self.inserts if name == table for row in rows]


def _write(path: Path, content: bytes = b"parquet") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_marketparquet_files_are_ordered_by_date_and_ignore_other_names(tmp_path: Path) -> None:
    _write(tmp_path / "stock_5min" / "stock_5min_2026-11-25.parquet")
    _write(tmp_path / "stock_5min" / "stock_5min_2026-11-24.parquet")
    _write(tmp_path / "etf_5min" / "etf_5min_2026-11-24.parquet")
    _write(tmp_path / "stock_5min" / "stock_5min_2026-11-23.parquet.part")
    _write(tmp_path / "stock_5min" / "etf_5min_2026-11-22.parquet")
    _write(tmp_path / "daily" / "stock_daily_2026-11-24.parquet")

    found = intraday_bars.marketparquet_files(tmp_path)
    assert [(day.isoformat(), dataset) for day, dataset, _ in found] == [
        ("2026-11-24", "etf_5min"), ("2026-11-24", "stock_5min"), ("2026-11-25", "stock_5min"),
    ]
    bounded = intraday_bars.marketparquet_files(tmp_path, start_date=date(2026, 11, 25), end_date=date(2026, 11, 25))
    assert [path.name for _, _, path in bounded] == ["stock_5min_2026-11-25.parquet"]


def test_marketparquet_insert_reads_new_york_wall_clock_and_labels_the_adjustment() -> None:
    sql = intraday_bars.marketparquet_insert_sql(date(2026, 11, 30))
    assert "toDateTime(toString(toDateTime(timestamp, 'UTC')), 'America/New_York')" in sql
    assert "'marketparquet', 'split', toDate('2026-11-30')" in sql
    assert "(source, symbol, asset_type, timestamp_utc," in sql and "SELECT 'marketparquet', symbol, asset_type," in sql
    assert sql.endswith("FORMAT Parquet")


def test_marketparquet_load_skips_logged_files_and_reports_without_writing(tmp_path: Path) -> None:
    first = _write(tmp_path / "stock_5min" / "stock_5min_2026-11-24.parquet", b"abc")
    _write(tmp_path / "stock_5min" / "stock_5min_2026-11-25.parquet", b"defgh")
    client = FakeClient(logged={"marketparquet": {first.name}})

    planned = intraday_bars.load_marketparquet(client, tmp_path, adjusted_as_of=date(2026, 11, 30))
    assert planned == {"files_found": 2, "files_already_loaded": 1, "files_loaded": 0, "bars_written": 0, "bytes_pending": 5}
    assert client.commands == [] and client.inserts == []

    loaded = intraday_bars.load_marketparquet(client, tmp_path, adjusted_as_of=date(2026, 11, 30), write=True, log=lambda _: None)
    assert loaded["files_loaded"] == 1 and loaded["bars_written"] == 5
    assert [data for _, data in client.commands] == [b"defgh"]
    assert client.rows(intraday_bars.LOG_TABLE) == [
        ("marketparquet", "stock_5min_2026-11-25.parquet", date(2026, 11, 25), 5, "bytes=5"),
    ]


def test_marketparquet_load_fails_when_clickhouse_reports_no_rows(tmp_path: Path) -> None:
    _write(tmp_path / "stock_5min" / "stock_5min_2026-11-25.parquet", b"")
    with pytest.raises(RuntimeError, match="no rows written"):
        intraday_bars.load_marketparquet(FakeClient(), tmp_path, adjusted_as_of=date(2026, 11, 30), write=True)


def test_extended_window_follows_new_york_clock_changes() -> None:
    assert intraday_bars.extended_session_window(date(2026, 11, 25)) == (
        datetime(2026, 11, 25, 9, 0, tzinfo=UTC), datetime(2026, 11, 26, 1, 0, tzinfo=UTC),
    )
    assert intraday_bars.extended_session_window(date(2026, 7, 15)) == (
        datetime(2026, 7, 15, 8, 0, tzinfo=UTC), datetime(2026, 7, 16, 0, 0, tzinfo=UTC),
    )


def test_alpaca_symbols_strip_the_delisted_suffix_and_drop_unusable_names() -> None:
    assert intraday_bars.alpaca_symbols(["twtr-DELISTED", "BRK.B", "SPY", "SPY", "bad symbol", "", "X-DELISTED", "1ABC"]) == [
        "BRK.B", "SPY", "TWTR", "X",
    ]


def test_price_rows_mark_raw_bars_as_unadjusted() -> None:
    stamp = datetime(2026, 11, 25, 14, 30, tzinfo=UTC)
    raw = ("SPY", stamp, date(2026, 11, 25), 1.0, 2.0, 0.5, 1.5, 100.0, 7, 1.2, "sip", "raw", stamp)
    split = raw[:11] + ("split", stamp)
    rows = intraday_bars.price_rows([raw, split], adjusted_as_of=date(2026, 11, 30))
    assert rows[0] == ("alpaca", "SPY", stamp, date(2026, 11, 25), 1.0, 2.0, 0.5, 1.5, 100.0, 7, 1.2, "sip", "raw", None, stamp)
    assert rows[1][12:14] == ("split", date(2026, 11, 30))
    assert len(rows[0]) == len(intraday_bars.PRICE_COLUMNS)


def test_runtime_credentials_come_from_the_secret_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(credential_store.ALPACA_CREDENTIALS_FILE_ENV, raising=False)
    assert credential_store.get_runtime_alpaca_credentials() is None

    secret = tmp_path / "alpaca_credentials"
    monkeypatch.setenv(credential_store.ALPACA_CREDENTIALS_FILE_ENV, str(secret))
    secret.write_text("{}\n", encoding="utf-8")
    assert credential_store.get_runtime_alpaca_credentials() is None

    secret.write_text(json.dumps({"api_key": "key-value", "api_secret": "secret-value"}), encoding="utf-8")
    assert credential_store.get_runtime_alpaca_credentials() == CREDENTIALS

    secret.write_text(json.dumps({"api_key": "key-value"}), encoding="utf-8")
    with pytest.raises(credential_store.CredentialStoreError, match="incomplete"):
        credential_store.get_runtime_alpaca_credentials()


class FakeAlpaca:
    """Serves a calendar, an asset list and one bar per requested symbol."""

    def __init__(self, sessions: list[str], *, refuse: str | None = None) -> None:
        self.sessions = sessions
        self.refuse = refuse
        self.bar_requests: list[dict] = []
        self.asset_requests = 0

    def get(self, url: str, *, headers, params, timeout):
        assert headers["APCA-API-KEY-ID"] == "key-value"
        if url.endswith("/v2/calendar"):
            return Response([{"date": day, "open": "09:30", "close": "16:00"} for day in self.sessions])
        if url.endswith("/v2/assets"):
            self.asset_requests += 1
            return Response([
                {"symbol": "AAPL", "exchange": "NASDAQ"}, {"symbol": "OTCX", "exchange": "OTC"},
                {"symbol": "SPY", "exchange": "ARCA"},
            ])
        self.bar_requests.append(dict(params))
        symbols = params["symbols"].split(",")
        if self.refuse in symbols:
            return Response({"message": "invalid symbol"}, status_code=400)
        return Response({"bars": {symbol: [{"t": params["start"], "o": 1, "h": 2, "l": 1, "c": 2, "v": 10}] for symbol in symbols}})

    def close(self) -> None:
        pass


LONG_AFTER = datetime(2026, 12, 1, tzinfo=UTC)


def _load(client: FakeClient, alpaca: FakeAlpaca, **overrides) -> dict[str, int]:
    arguments = dict(
        credentials=CREDENTIALS, environment="paper", start_date=date(2026, 11, 24), end_date=date(2026, 11, 25),
        write=True, request_interval_seconds=0, now=LONG_AFTER, session=alpaca, log=lambda _: None,
    )
    arguments.update(overrides)
    return intraday_bars.load_alpaca(client, **arguments)


def test_alpaca_load_uses_stored_symbols_newest_first_and_skips_logged_sessions() -> None:
    client = FakeClient(
        logged={"alpaca": {"2026-11-25:sip:raw"}},
        stored={date(2026, 11, 24): ["SPY", "TWTR-DELISTED"]},
    )
    alpaca = FakeAlpaca(["2026-11-24", "2026-11-25"])
    summary = _load(client, alpaca)

    assert summary["sessions_found"] == 2 and summary["sessions_pending"] == 1 and summary["sessions_loaded"] == 1
    assert [request["symbols"] for request in alpaca.bar_requests] == ["SPY,TWTR"]
    assert alpaca.bar_requests[0]["start"] == "2026-11-24T09:00:00Z" and alpaca.bar_requests[0]["end"] == "2026-11-25T01:00:00Z"
    assert alpaca.bar_requests[0]["feed"] == "sip" and alpaca.bar_requests[0]["adjustment"] == "raw"
    assert sorted(row[1] for row in client.rows(intraday_bars.PRICE_TABLE)) == ["SPY", "TWTR"]
    assert client.rows(intraday_bars.LOG_TABLE) == [
        ("alpaca", "2026-11-24:sip:raw", date(2026, 11, 24), 2, "symbols=2 symbol_source=stored requests=1"),
    ]
    assert len(client.rows(intraday_bars.CALENDAR_TABLE)) == 2


def test_alpaca_load_falls_back_to_current_listings_and_leaves_out_otc() -> None:
    client = FakeClient()
    alpaca = FakeAlpaca(["2026-11-24", "2026-11-25"])
    summary = _load(client, alpaca)

    assert summary["sessions_loaded"] == 2 and alpaca.asset_requests == 1
    assert [request["symbols"] for request in alpaca.bar_requests] == ["AAPL,SPY", "AAPL,SPY"]
    assert [row[1] for row in client.rows(intraday_bars.LOG_TABLE)] == ["2026-11-25:sip:raw", "2026-11-24:sip:raw"]


def test_alpaca_dry_run_and_explicit_symbols_never_mark_a_session_done() -> None:
    client = FakeClient()
    alpaca = FakeAlpaca(["2026-11-24"])
    assert _load(client, alpaca, write=False)["sessions_pending"] == 1
    assert client.inserts == [] and alpaca.bar_requests == []

    summary = _load(client, alpaca, symbols=["spy"])
    assert summary["bars_written"] == 1 and summary["sessions_loaded"] == 0
    assert client.rows(intraday_bars.LOG_TABLE) == []


def test_alpaca_session_inside_the_sip_delay_is_loaded_but_not_logged() -> None:
    client = FakeClient(stored={date(2026, 11, 25): ["SPY"]})
    alpaca = FakeAlpaca(["2026-11-25"])
    summary = _load(client, alpaca, start_date=date(2026, 11, 25), now=datetime(2026, 11, 25, 23, 2, tzinfo=UTC))

    assert summary["sessions_incomplete"] == 1 and summary["sessions_loaded"] == 0
    assert alpaca.bar_requests[0]["end"] == "2026-11-25T22:45:00Z"
    assert client.rows(intraday_bars.LOG_TABLE) == []


def test_refused_batch_is_halved_until_the_bad_symbol_is_isolated() -> None:
    alpaca = FakeAlpaca([], refuse="BAD")
    start, end = intraday_bars.extended_session_window(date(2026, 11, 25))
    rows, _calls = intraday_bars._fetch_batch(
        ["AAA", "BAD", "CCC", "DDD"], start_utc=start, end_utc=end, credentials=CREDENTIALS,
        feed="sip", adjustment="raw", request_interval_seconds=0, session=alpaca,
    )
    assert sorted(row[0] for row in rows) == ["AAA", "CCC", "DDD"]


def test_rejected_credentials_are_not_retried_as_a_bad_symbol() -> None:
    class Rejecting:
        def get(self, url: str, *, headers, params, timeout):
            return Response({}, status_code=403)

    start, end = intraday_bars.extended_session_window(date(2026, 11, 25))
    with pytest.raises(alpaca_bars.AlpacaImportError, match="rejected"):
        intraday_bars._fetch_batch(
            ["AAA", "BBB"], start_utc=start, end_utc=end, credentials=CREDENTIALS,
            feed="sip", adjustment="raw", request_interval_seconds=0, session=Rejecting(),
        )
