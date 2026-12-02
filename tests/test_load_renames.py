"""The daily load's rename step (ADR 0024, "Consequences"), on synthetic data."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import sigmarail.load as load
import sigmarail.price_renames as price_renames
from sigmarail.price_renames import Rename

TODAY = date(2026, 12, 2)
NEW = Rename(date(2026, 11, 30), "MERC", "MERCQ")
LOGGED = Rename(date(2026, 11, 20), "SATS", "ECHO")
OLD = Rename(date(2026, 9, 1), "AAA", "BBB")  # older than the lookback


class _Client:
    def __init__(self, logged=()):
        self.logged = list(logged)

    def query(self, sql, parameters=None):
        if sql.startswith("EXISTS TABLE"):
            return SimpleNamespace(result_rows=[(1 if self.logged else 0,)])
        return SimpleNamespace(result_rows=[(r.date, r.old, r.new) for r in self.logged])


class _Renamer:
    instances: list = []

    def __init__(self, client, *, apply=False, **_):
        self.client, self.apply, self.runs = client, apply, []
        _Renamer.instances.append(self)

    def distinct_renames(self):
        return [OLD, LOGGED, NEW]

    def run(self, renames=None, *, tickers=None):
        self.runs.append((list(renames), set(tickers)))
        return []


class _Loader:
    def __init__(self, tmp_path: Path, client, rows=None):
        self.client, self.data_dir = client, tmp_path
        self.rows = rows or {"SEP": 1250, "SFP": 0}
        self.calls = []

    def download_data(self, table_name, start_date=None, end_date=None, incremental=True, *, years=None, tickers=None):
        self.calls.append(("download", table_name, incremental, tuple(tickers or ())))
        path = self.data_dir / f"SHARADAR_{table_name}_{'_'.join(tickers)}.csv"
        path.write_text("ticker,date\n", encoding="utf-8")
        return path, self.rows[table_name], None


@pytest.fixture
def renamer(monkeypatch):
    _Renamer.instances = []
    monkeypatch.setattr(price_renames, "PriceRenamer", _Renamer)
    monkeypatch.setattr(price_renames, "report", lambda results, applied, limit=25: "report")
    return _Renamer


def test_recent_renames_are_the_last_30_days():
    assert load.recent_renames([OLD, LOGGED, NEW], TODAY) == [LOGGED, NEW]
    assert load.recent_renames([Rename(date(2026, 12, 3), "X", "Y")], TODAY) == [], "never a future date"


def test_new_symbols_are_fetched_and_loaded_before_their_renames_are_checked(tmp_path, renamer, monkeypatch):
    loader = _Loader(tmp_path, _Client(logged=[LOGGED]))
    loaded, spliced = [], []
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: loaded.append((path, table)) or True)
    monkeypatch.setattr(load, "splice_older_bars_from_csv", lambda client, table, path: spliced.append(table) or 0)

    load.apply_new_renames(loader, today=TODAY)

    # Only the unlogged rename's new symbol, over its whole served window.
    assert loader.calls == [("download", "SEP", False, ("MERCQ",)), ("download", "SFP", False, ("MERCQ",))]
    assert loaded == [("SHARADAR_SEP_MERCQ.csv", "sep")], "an empty SFP download is not loaded"
    assert spliced == ["sep"]
    (instance,) = renamer.instances
    assert instance.apply is False, "read-only unless asked to apply"
    assert instance.runs == [([LOGGED, NEW], {"SATS", "ECHO", "MERC", "MERCQ"})]


def test_apply_writes_only_when_asked(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: True)
    monkeypatch.setattr(load, "splice_older_bars_from_csv", lambda client, table, path: 0)
    load.apply_new_renames(_Loader(tmp_path, _Client()), apply=True, today=TODAY)
    assert renamer.instances[0].apply is True


def test_no_recent_renames_downloads_nothing(tmp_path, renamer):
    loader = _Loader(tmp_path, _Client())
    assert load.apply_new_renames(loader, today=date(2027, 6, 1)) == []
    assert loader.calls == [] and renamer.instances[0].runs == []


def test_a_failed_load_stops_before_the_renames(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: False)
    monkeypatch.setattr(load, "splice_older_bars_from_csv", lambda client, table, path: 0)
    # Nothing logged yet: both recent renames' new symbols are fetched.
    with pytest.raises(RuntimeError, match="loading SHARADAR_SEP_ECHO_MERCQ.csv into sep failed"):
        load.apply_new_renames(_Loader(tmp_path, _Client()), today=TODAY)
    assert renamer.instances[0].runs == []


def test_the_nightly_log_gets_one_summary_line_with_would_apply_and_refused_counts():
    from sigmarail.price_renames import APPLIED, NOTHING_TO_MOVE, REFUSED, Bar, RenameResult
    bar = Bar(date(2021, 9, 1), 1, 1, 1, 1, 1, 1, 1)
    ok = RenameResult(NEW, "sep", APPLIED, moved=[bar, bar], superseded=[bar])
    ok._moved_originals = [(bar, "moved"), (bar, "moved")]
    results = [
        ok,
        RenameResult(LOGGED, "sep", REFUSED, check="closeunadj_mismatch"),
        RenameResult(OLD, "sfp", REFUSED, check="old_symbol_listing"),
        RenameResult(OLD, "sep", NOTHING_TO_MOVE),
    ]
    line = load.rename_step_summary(results, applied=False)
    assert line == (
        "RENAME STEP (read-only, renames from the last 30 days): 4 checked; would apply 1 "
        "(rows moved 2, old rows removed 3); refused 2 (closeunadj_mismatch 1, old_symbol_listing 1); "
        "nothing to move 1; already applied 0"
    )
    assert load.rename_step_summary([], applied=True).startswith("RENAME STEP (applied, ")


def _args(**overrides):
    base = dict(no_renames=False, download=True, tickers=None, years=None, tables=None)
    base.update(overrides)
    return argparse.Namespace(**base)


@pytest.mark.parametrize(
    "overrides, ok, expected",
    [
        ({}, True, True),
        ({"tables": ["actions"]}, True, True),
        ({"tables": ["sf1", "daily"]}, True, False),
        ({"tickers": ["IESC"]}, True, False),
        ({"years": "5"}, True, False),
        ({"download": False}, True, False),
        ({"no_renames": True}, True, False),
        ({}, False, False),
    ],
)
def test_only_a_full_successful_download_checks_renames(overrides, ok, expected):
    assert load.should_check_renames(_args(**overrides), ok) is expected


def _run_main(monkeypatch, argv, step):
    loader = MagicMock()
    loader.SHARADAR_TABLES = {"ACTIONS": {"date_field": "date"}}
    loader.download_data.return_value = (None, 0, None)
    loader.load_csv_files.return_value = True
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", *argv])
    with (
        patch("sigmarail.load.DataLoader", return_value=loader),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
        patch("sigmarail.load.apply_new_renames", step),
    ):
        return load.main()


def test_the_daily_load_runs_the_rename_step_read_only_by_default(monkeypatch):
    step = MagicMock(return_value=[])
    assert _run_main(monkeypatch, ["--download", "--tables", "ACTIONS", "--no-splice"], step) == 0
    assert step.call_args.kwargs == {"apply": False}
    step = MagicMock(return_value=[])
    assert _run_main(monkeypatch, ["--download", "--tables", "ACTIONS", "--no-splice", "--apply-renames"], step) == 0
    assert step.call_args.kwargs == {"apply": True}


def test_a_failed_rename_step_fails_the_load_so_populate_does_not_run(monkeypatch):
    step = MagicMock(side_effect=RuntimeError("download failed"))
    assert _run_main(monkeypatch, ["--download", "--tables", "ACTIONS", "--no-splice"], step) == 1
