"""Exercise the five-minute bar schema and both loaders in test ClickHouse."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from sigmarail import intraday_bars
from sigmarail.database import _split_sql_statements
from sigmarail.intraday_schema import schema_path

UTC = timezone.utc


def test_marketparquet_and_alpaca_bars_land_in_one_table(global_client, tmp_path: Path) -> None:
    database = global_client.query("SELECT currentDatabase()").result_rows[0][0]
    assert database == "sigmarail_test", f"Refusing integration test against {database!r}"
    for statement in _split_sql_statements(schema_path().read_text(encoding="utf-8")):
        global_client.command(statement)

    symbol = f"ZZ{uuid4().hex[:10].upper()}"
    delisted = f"{symbol}-DELISTED"
    # A MarketParquet file labels New York wall-clock times as UTC: 09:30 and 16:00 on a winter day.
    parquet = global_client.raw_query(
        "SELECT toDateTime64(t, 6, 'UTC') AS timestamp, s AS symbol, 'Stock' AS asset_type, "
        "10.5 AS open, 11.0 AS high, 10.0 AS low, 10.75 AS close, 1200.5 AS volume "
        "FROM values('t String, s String', "
        f"('2026-11-25 09:30:00', '{symbol}'), ('2026-11-25 16:00:00', '{delisted}')) FORMAT Parquet"
    )
    # The archive lists some symbols in both files on the same day: here an ETF bar with the
    # stock bar's symbol and time, and different prices.
    etf_parquet = global_client.raw_query(
        "SELECT toDateTime64('2026-11-25 09:30:00', 6, 'UTC') AS timestamp, "
        f"'{symbol}' AS symbol, 'ETF' AS asset_type, "
        "20.5 AS open, 21.0 AS high, 20.0 AS low, 20.75 AS close, 300.0 AS volume FORMAT Parquet"
    )
    file_name = "stock_5min_2026-11-25.parquet"
    etf_file_name = "etf_5min_2026-11-25.parquet"
    root = tmp_path / symbol
    (root / "stock_5min").mkdir(parents=True)
    (root / "etf_5min").mkdir()
    (root / "stock_5min" / file_name).write_bytes(parquet)
    (root / "etf_5min" / etf_file_name).write_bytes(etf_parquet)

    global_client.command(
        f"ALTER TABLE {intraday_bars.LOG_TABLE} DELETE WHERE source = 'marketparquet' "
        f"AND unit IN ('{file_name}', '{etf_file_name}') SETTINGS mutations_sync = 1"
    )
    loaded = intraday_bars.load_marketparquet(
        global_client, root, adjusted_as_of=date(2026, 11, 30), write=True, log=lambda _: None,
    )
    assert loaded["files_loaded"] == 2 and loaded["bars_written"] == 3
    again = intraday_bars.load_marketparquet(global_client, root, adjusted_as_of=date(2026, 11, 30), write=True)
    assert again["files_loaded"] == 0 and again["files_already_loaded"] == 2

    rows = global_client.query(
        "SELECT symbol, asset_type, timestamp_utc, session_date, close, volume, feed, adjustment, adjusted_as_of "
        f"FROM {intraday_bars.PRICE_TABLE} FINAL WHERE source = 'marketparquet' AND symbol IN ({{a:String}}, {{b:String}}) "
        "ORDER BY timestamp_utc, asset_type",
        parameters={"a": symbol, "b": delisted},
    ).result_rows
    # The stock bar and the ETF bar share a symbol and a time, and both are kept.
    assert rows == [
        (symbol, "ETF", datetime(2026, 11, 25, 14, 30), date(2026, 11, 25), 20.75, 300.0, "marketparquet", "split", date(2026, 11, 30)),
        (symbol, "Stock", datetime(2026, 11, 25, 14, 30), date(2026, 11, 25), 10.75, 1200.5, "marketparquet", "split", date(2026, 11, 30)),
        (delisted, "Stock", datetime(2026, 11, 25, 21, 0), date(2026, 11, 25), 10.75, 1200.5, "marketparquet", "split", date(2026, 11, 30)),
    ]
    # The stored symbols for the session are the Alpaca request list, without the suffix.
    assert symbol in intraday_bars.stored_symbols(global_client, date(2026, 11, 25))

    class Response:
        status_code = 200
        headers: dict[str, str] = {}

        def __init__(self, payload: object) -> None:
            self.payload = payload

        def json(self) -> object:
            return self.payload

    class FakeAlpaca:
        def get(self, url: str, *, headers, params, timeout):
            if url.endswith("/v2/calendar"):
                return Response([{"date": "2026-11-25", "open": "09:30", "close": "16:00"}])
            assert params["symbols"] == symbol
            return Response({"bars": {symbol: [
                {"t": "2026-11-25T14:30:00Z", "o": 84.0, "h": 88.0, "l": 80.0, "c": 86.0, "v": 150.0, "n": 3, "vw": 85.5},
            ]}})

        def close(self) -> None:
            pass

    summary = intraday_bars.load_alpaca(
        global_client, credentials={"api_key": "fixture-key", "api_secret": "fixture-secret"}, environment="paper",
        start_date=date(2026, 11, 25), end_date=date(2026, 11, 25), symbols=[symbol], write=True,
        request_interval_seconds=0, now=datetime(2026, 12, 1, tzinfo=UTC), session=FakeAlpaca(), log=lambda _: None,
    )
    assert summary["bars_written"] == 1

    both = global_client.query(
        "SELECT source, asset_type, timestamp_utc, close, volume, trade_count, vwap, feed, adjustment, adjusted_as_of "
        f"FROM {intraday_bars.PRICE_TABLE} FINAL WHERE symbol = {{a:String}} AND timestamp_utc = '2026-11-25 14:30:00' "
        "ORDER BY source, asset_type",
        parameters={"a": symbol},
    ).result_rows
    assert both == [
        ("alpaca", "", datetime(2026, 11, 25, 14, 30), 86.0, 150.0, 3, 85.5, "sip", "raw", None),
        ("marketparquet", "ETF", datetime(2026, 11, 25, 14, 30), 20.75, 300.0, None, None, "marketparquet", "split", date(2026, 11, 30)),
        ("marketparquet", "Stock", datetime(2026, 11, 25, 14, 30), 10.75, 1200.5, None, None, "marketparquet", "split", date(2026, 11, 30)),
    ]
