"""A failed pre-load price splice fails the load step (#394)."""

from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import sigmarail.load as load


def _run(monkeypatch, splice):
    loader = MagicMock()
    loader.SHARADAR_TABLES = {"SEP": {"date_field": "lastupdated"}}
    loader.download_data.return_value = (None, 0, None)
    loader.load_csv_files.return_value = True
    loader.backup_csv_files.return_value = True
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", "--download", "--tables", "SEP", "--no-renames", "--backup"])
    monkeypatch.setattr(load.app_config, "mode", "prod")
    with (
        patch("sigmarail.load.DataLoader", return_value=loader),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
        patch("sigmarail.load.splice_downloaded_price_csvs", splice),
    ):
        return load.main(), loader


def test_a_splice_exception_fails_the_load_before_the_restated_window_loads(monkeypatch, capsys, caplog):
    splice = MagicMock(side_effect=RuntimeError("Code: 252. DB::Exception: Too many partitions (TOO_MANY_PARTS)"))
    code, loader = _run(monkeypatch, splice)
    assert code == 1, "daily-update.sh logs 'ERROR: Failed' for a non-zero exit"
    splice.assert_called_once()
    loader.load_csv_files.assert_not_called()
    loader.backup_csv_files.assert_not_called()
    assert "PRE-LOAD PRICE SPLICE FAILED: Code: 252" in capsys.readouterr().out
    assert any(r.levelname == "ERROR" and "splice failed" in r.getMessage() for r in caplog.records)
    assert "continuing with load" not in caplog.text


def test_a_successful_splice_still_loads(monkeypatch):
    splice = MagicMock(return_value={"sep": 3})
    code, loader = _run(monkeypatch, splice)
    assert code == 0
    loader.load_csv_files.assert_called_once()
