"""Unit tests for sigmarail-load download summary helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch
import sys

import pandas as pd

from sigmarail.load import earliest_date_from_csv, format_download_earliest_date, main


def test_earliest_date_from_csv(tmp_path: Path) -> None:
    csv_path = tmp_path / "SHARADAR_DAILY_2026-06-01.csv"
    pd.DataFrame(
        {"date": ["2026-06-03", "2026-06-01", "2026-06-02"], "close": [1, 2, 3]}
    ).to_csv(csv_path, index=False)
    assert earliest_date_from_csv(csv_path, "date") == "2026-06-01"


def test_earliest_date_from_csv_empty_file(tmp_path: Path) -> None:
    csv_path = tmp_path / "empty.csv"
    csv_path.write_text("date,close\n", encoding="utf-8")
    assert earliest_date_from_csv(csv_path, "date") is None


def test_earliest_date_from_csv_no_date_field(tmp_path: Path) -> None:
    csv_path = tmp_path / "source_without_date.csv"
    csv_path.write_text("table,indicator\nx,y\n", encoding="utf-8")
    assert earliest_date_from_csv(csv_path, None) is None


def test_format_download_earliest_date() -> None:
    assert format_download_earliest_date("2026-01-01", has_date_field=True) == "2026-01-01"
    assert format_download_earliest_date(None, has_date_field=True) == "-"
    assert format_download_earliest_date(None, has_date_field=False) == "n/a"


def test_main_reports_download_failure_even_when_existing_csvs_load(monkeypatch) -> None:
    loader = MagicMock()
    loader.SHARADAR_TABLES = {"SEP": {"date_field": "lastupdated"}}
    loader.download_data.side_effect = RuntimeError("Sharadar unavailable")
    loader.load_csv_files.return_value = True
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", "--download", "--tables", "SEP", "--no-splice"])

    with (
        patch("sigmarail.load.DataLoader", return_value=loader),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
    ):
        assert main() == 1

    loader.load_csv_files.assert_called_once_with(tables=["sep"])


def test_the_load_exits_1_when_a_download_runs_out_of_retries(monkeypatch, tmp_path) -> None:
    """#562: through the real DataLoader.download_data and Sharadar client, a vendor that keeps
    answering 503 ends the load with exit code 1 once the retries run out."""
    from types import SimpleNamespace

    from sigmarail import sharadar_client

    class Unavailable:
        status_code, reason = 503, "Service Unavailable"

    calls = []
    monkeypatch.setattr(sharadar_client, "_sleep", lambda seconds: None)
    monkeypatch.setattr(sharadar_client.requests, "get", lambda *a, **k: calls.append(k) or Unavailable())
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", "--download", "--tables", "SEP", "--no-splice",
                                      "--start-date", "2026-12-04", "--end-date", "2026-12-04"])
    loaded = []

    with (
        patch("sigmarail.load.get_client", return_value=MagicMock()),
        patch("sigmarail.load.get_project_root", return_value=str(tmp_path)),
        patch("sigmarail.load.get_data_config", return_value=SimpleNamespace(root="data")),
        patch("sigmarail.load.get_sharadar_config",
              return_value=SimpleNamespace(api_key="secret-key", base_url="https://api.sharadar.com/v1.0")),
        patch("sigmarail.load.DataLoader.load_csv_files", side_effect=lambda **k: loaded.append(k) or True),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
    ):
        assert main() == 1

    assert len(calls) == sharadar_client.RETRY_ATTEMPTS
    assert loaded == [{"tables": ["sep"]}]


def test_a_failed_tickers_download_removes_the_combined_csv_of_an_earlier_run(tmp_path) -> None:
    """#562: TICKERS joins its stock and fund parts into one CSV; a failed part removes that file
    when an earlier run left one, so it is not loaded as this run's download."""
    import pytest

    from sigmarail.load import DataLoader
    from sigmarail.sharadar_client import SharadarDownloadError

    loader = DataLoader.__new__(DataLoader)
    loader.api_key, loader.base_url = "secret-key", "https://api.sharadar.com/v1.0"
    combined = tmp_path / "SHARADAR_TICKERS.csv"
    combined.write_text("ticker,table\nOLD,SEP\n", encoding="utf-8")
    with patch("sigmarail.load.download_table_with_pagination", side_effect=SharadarDownloadError("HTTP 503")):
        with pytest.raises(SharadarDownloadError):
            loader._download_tickers_sep_and_sfp(combined, {})
    assert not combined.exists()
