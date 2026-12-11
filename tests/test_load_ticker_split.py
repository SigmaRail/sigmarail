"""The loader hands the download its stored ticker list for ticker-range splits (#921)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from sigmarail.load import DataLoader


def _loader(tmp_path, client):
    loader = DataLoader.__new__(DataLoader)  # no config or connection: the test sets what it uses
    loader.client = client
    loader.api_key, loader.base_url, loader.data_dir = "secret-key", "https://api.sharadar.com/v1.0", tmp_path
    return loader


def test_the_download_gets_the_stored_tickers_read_only_and_only_when_asked(tmp_path):
    client = MagicMock()
    client.query.return_value.result_rows = [("AAPL",), ("MSFT",)]
    seen = {}

    def download(**kwargs):
        seen["split_tickers"] = kwargs["split_tickers"]
        kwargs["output_path"].write_text("ticker,date\n", encoding="utf-8")
        return 0

    loader = _loader(tmp_path, client)
    with patch("sigmarail.load.download_table_with_pagination", side_effect=download):
        loader.download_data("METRICS", "2026-12-08", "2026-12-08", incremental=False)

    client.query.assert_not_called()  # nothing read until a piece needs split points
    assert list(seen["split_tickers"]()) == ["AAPL", "MSFT"]
    assert list(seen["split_tickers"]()) == ["AAPL", "MSFT"]
    assert client.query.call_count == 1
    sql = client.query.call_args[0][0]
    assert sql.lstrip().upper().startswith("SELECT DISTINCT TICKER FROM") and sql.rstrip().endswith(".tickers")
