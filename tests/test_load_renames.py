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
    def __init__(self, logged=(), first=None):
        self.logged = list(logged)
        self.first = dict(first or {})  # (table, ticker) -> earliest stored date

    def query(self, sql, parameters=None):
        if sql.startswith("EXISTS TABLE"):
            return SimpleNamespace(result_rows=[(1 if self.logged else 0,)])
        if "min(date)" in sql:
            table = "sfp" if "FROM sfp" in sql else "sep"
            return SimpleNamespace(result_rows=[
                (t, d) for (tb, t), d in self.first.items() if tb == table and t in parameters["t"]])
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


def test_a_failed_load_stops_before_the_renames_and_says_rows_were_loading(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: False)
    monkeypatch.setattr(load, "splice_older_bars_from_csv", lambda client, table, path: 0)
    # Nothing logged yet: both recent renames' new symbols are fetched.
    with pytest.raises(load.RenameStepError, match="loading SHARADAR_SEP_ECHO_MERCQ.csv into sep failed") as err:
        load.apply_new_renames(_Loader(tmp_path, _Client()), today=TODAY)
    assert err.value.inserted is True
    assert renamer.instances[0].runs == []


def test_a_failed_download_is_a_step_error_before_any_row_loads(tmp_path, renamer, monkeypatch):
    loader = _Loader(tmp_path, _Client())
    loader.download_data = MagicMock(side_effect=RuntimeError("Read timed out"))
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: pytest.fail("nothing to load"))
    with pytest.raises(load.RenameStepError, match="Read timed out") as err:
        load.apply_new_renames(loader, today=TODAY)
    assert err.value.inserted is False
    assert load.rename_step_failure_exits(err.value, applied=False) is False, "populate still runs"
    assert load.rename_step_failure_exits(err.value, applied=True) is True


def test_a_renamer_query_error_is_a_step_error(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: True)
    monkeypatch.setattr(load, "splice_older_bars_from_csv", lambda client, table, path: 0)
    monkeypatch.setattr(_Renamer, "run", lambda self, renames=None, tickers=None: (_ for _ in ()).throw(
        RuntimeError("Code: 241. MEMORY_LIMIT_EXCEEDED")))
    loader = _Loader(tmp_path, _Client(first={("sep", "MERCQ"): date(2021, 9, 30), ("sep", "ECHO"): date(2008, 1, 2)}))
    with pytest.raises(load.RenameStepError, match="MEMORY_LIMIT_EXCEEDED") as err:
        load.apply_new_renames(loader, today=TODAY)
    assert err.value.inserted is False, "read-only, and nothing was fetched"


def test_a_symbol_is_fetched_once(tmp_path, renamer, monkeypatch):
    # MERCQ already has stored rows from before its rename (an earlier night's
    # fetch): nothing is downloaded again, though the rename is not logged.
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: pytest.fail("nothing to load"))
    client = _Client(logged=[LOGGED], first={("sep", "MERCQ"): date(2021, 9, 30)})
    loader = _Loader(tmp_path, client)
    load.apply_new_renames(loader, today=TODAY)
    assert loader.calls == []
    assert renamer.instances[0].runs == [([LOGGED, NEW], {"SATS", "ECHO", "MERC", "MERCQ"})], "still checked"
    # A new symbol whose stored rows start on its rename date has not been fetched.
    assert load.symbols_to_fetch([NEW], set(), {"MERCQ": NEW.date}) == ["MERCQ"]


def test_a_rename_logged_for_sep_only_is_not_fetched_again_and_still_checked(tmp_path, renamer, monkeypatch):
    # The move log is per table; the fetch covers both tables, so a rename
    # logged for SEP is not refetched, and the renamer still checks its SFP part.
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: pytest.fail("nothing to load"))
    sep_only = SimpleNamespace(date=NEW.date, old=NEW.old, new=NEW.new)
    loader = _Loader(tmp_path, _Client(logged=[LOGGED, sep_only]))
    load.apply_new_renames(loader, today=TODAY)
    assert loader.calls == []
    assert renamer.instances[0].runs[0][0] == [LOGGED, NEW]


def test_no_splice_is_honoured(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: True)
    monkeypatch.setattr(load, "splice_older_bars_from_csv", lambda *a, **k: pytest.fail("--no-splice"))
    load.apply_new_renames(_Loader(tmp_path, _Client(logged=[LOGGED])), splice=False, today=TODAY)


def test_an_empty_download_warns(tmp_path, renamer, monkeypatch, caplog):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: pytest.fail("nothing to load"))
    loader = _Loader(tmp_path, _Client(logged=[LOGGED]), rows={"SEP": 0, "SFP": 0})
    with caplog.at_level("WARNING", logger="sigmarail.load"):
        load.apply_new_renames(loader, today=TODAY)
    assert "served no SEP or SFP rows for renamed symbol(s) MERCQ" in caplog.text


def test_a_refused_rename_exits_0_and_is_reported_again_the_next_night(tmp_path, monkeypatch, capsys):
    # The real renamer on an in-memory client: PMGMU -> PMGMU1 is refused
    # (its own TICKERS row covers its rows), nothing is logged, and the next
    # night checks and reports it again.
    from tests.test_price_renames import PMGMU, _FakeClient, _bars, _days
    from sigmarail.price_renames import Listing, REFUSED
    pmgmu = Rename(TODAY - __import__("datetime").timedelta(days=3), PMGMU.old, PMGMU.new)
    bars = {("sep", "PMGMU"): _bars(_days("2021-03-01", "2021-03-31"), 10.0, closeunadj=10.09),
            ("sep", "PMGMU1"): _bars(_days("2021-03-01", "2021-03-31"), 10.0, closeunadj=9.98)}
    listings = [("sep", Listing("PMGMU1", "634753", date(2021, 3, 1), None)),
                ("sep", Listing("PMGMU", "633986", date(2021, 3, 1), date(2023, 7, 21)))]
    fake = _FakeClient(bars, listings, [pmgmu])
    monkeypatch.setattr(load, "logged_renames", lambda client: set())
    monkeypatch.setattr(load, "stored_first_dates", lambda client, tickers: {"PMGMU1": date(2021, 3, 1)})
    loader = SimpleNamespace(client=fake, data_dir=tmp_path, download_data=MagicMock())
    for night in range(2):
        results = load.apply_new_renames(loader, today=TODAY)
        assert [r.status for r in results] == [REFUSED]
        assert "refused 1 (old_symbol_listing 1)" in capsys.readouterr().out
    assert fake.writes == [], "read-only"
    loader.download_data.assert_not_called()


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


def _run_main(monkeypatch, argv, step, *, load_ok=True):
    calls = MagicMock()  # records the order of load, rename step and backup
    loader = calls.loader
    loader.SHARADAR_TABLES = {"ACTIONS": {"date_field": "date"}}
    loader.download_data.return_value = (None, 0, None)
    loader.load_csv_files.return_value = load_ok
    loader.backup_csv_files.return_value = True
    calls.attach_mock(step, "step")
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", *argv])
    monkeypatch.setattr(load.app_config, "mode", "prod")
    with (
        patch("sigmarail.load.DataLoader", return_value=loader),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
        patch("sigmarail.load.apply_new_renames", step),
    ):
        code = load.main()
    order = [c[0] for c in calls.mock_calls if c[0] in ("loader.load_csv_files", "step", "loader.backup_csv_files")]
    return code, order


DAILY = ["--download", "--tables", "ACTIONS", "--no-splice", "--backup"]


def test_the_daily_load_runs_the_rename_step_read_only_after_the_load_and_before_the_backup(monkeypatch):
    step = MagicMock(return_value=[])
    code, order = _run_main(monkeypatch, DAILY, step)
    assert code == 0 and order == ["loader.load_csv_files", "step", "loader.backup_csv_files"]
    assert step.call_args.kwargs == {"apply": False, "splice": False}
    step = MagicMock(return_value=[])
    assert _run_main(monkeypatch, [*DAILY, "--apply-renames"], step)[0] == 0
    assert step.call_args.kwargs["apply"] is True


def test_a_failed_load_skips_the_rename_step(monkeypatch):
    step = MagicMock(return_value=[])
    code, order = _run_main(monkeypatch, DAILY, step, load_ok=False)
    assert code == 1 and order == ["loader.load_csv_files"]


def test_a_failed_read_only_step_that_loaded_nothing_lets_populate_run(monkeypatch, capsys):
    step = MagicMock(side_effect=load.RenameStepError("Read timed out", inserted=False))
    code, order = _run_main(monkeypatch, DAILY, step)
    assert code == 0, "the load succeeds, so the daily update runs populate"
    assert order == ["loader.load_csv_files", "step", "loader.backup_csv_files"]
    assert "RENAME STEP FAILED: Read timed out" in capsys.readouterr().out


def test_a_failed_step_that_loaded_rows_or_applies_stops_before_populate(monkeypatch):
    step = MagicMock(side_effect=load.RenameStepError("loading failed", inserted=True))
    assert _run_main(monkeypatch, DAILY, step)[0] == 1
    step = MagicMock(side_effect=load.RenameStepError("Read timed out", inserted=False))
    assert _run_main(monkeypatch, [*DAILY, "--apply-renames"], step)[0] == 1


def test_a_splice_failure_in_the_rename_step_counts_as_rows_written_and_stops_the_update(tmp_path, renamer, monkeypatch):
    """#394: a splice writes scaled bars, so its failure must stop the daily update before populate."""
    from sigmarail.splice_price_history import SpliceError

    def boom(client, table, path):
        raise SpliceError("Code: 252. TOO_MANY_PARTS", table=table, windows_written=[])

    monkeypatch.setattr(load, "splice_older_bars_from_csv", boom)
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: pytest.fail("no load after a failed splice"))
    with pytest.raises(load.RenameStepError, match="TOO_MANY_PARTS") as err:
        load.apply_new_renames(_Loader(tmp_path, _Client(logged=[LOGGED])), today=TODAY)
    assert err.value.inserted is True
    assert load.rename_step_failure_exits(err.value, applied=False) is True
    assert renamer.instances[0].runs == []


def test_the_daily_load_stops_when_the_rename_steps_splice_fails(monkeypatch):
    step = MagicMock(side_effect=load.RenameStepError("splice failed", inserted=True))
    code, order = _run_main(monkeypatch, DAILY, step)
    assert code == 1 and order == ["loader.load_csv_files", "step"], "no backup, and populate does not run"
