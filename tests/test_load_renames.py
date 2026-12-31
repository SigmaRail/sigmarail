"""The daily load's rename step (ADR 0024, "Consequences"), on synthetic data."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import socket
import sys
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

import sigmarail.load as load
import sigmarail.price_renames as price_renames
from sigmarail import fundamentals_renames, ticker_identity
from sigmarail.price_adjustment import Report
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
        if "serverUUID" in sql:  # the price writer's lock is named for the server
            return SimpleNamespace(result_rows=[("test-load-renames", "none")])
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
        self.served = {}  # table -> the tickers its file has rows for
        self.calls = []
        self.price_reports, self.check_prices = [], True

    def download_data(self, table_name, start_date=None, end_date=None, incremental=True, *, years=None, tickers=None):
        self.calls.append(("download", table_name, incremental, tuple(tickers or ())))
        path = self.data_dir / f"SHARADAR_{table_name}_{'_'.join(tickers)}.csv"
        served = [f"{ticker},2026-12-01\n" for ticker in self.served.get(table_name, ())]
        path.write_text("".join(["ticker,date\n", *served]), encoding="utf-8")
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
    loaded = []
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: loaded.append((path, table)) or True)

    load.apply_new_renames(loader, today=TODAY)

    # Only the unlogged rename's new symbol, over its whole served window.
    assert loader.calls == [("download", "SEP", False, ("MERCQ",)), ("download", "SFP", False, ("MERCQ",))]
    assert loaded == [("SHARADAR_SEP_MERCQ.csv", "sep")], "an empty SFP download is not loaded"
    (instance,) = renamer.instances
    assert instance.apply is False, "read-only unless asked to apply"
    assert instance.runs == [([LOGGED, NEW], {"SATS", "ECHO", "MERC", "MERCQ"})]


def test_apply_writes_only_when_asked(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "finish_open_runs", lambda client, table, check: Report())
    monkeypatch.setattr(load, "check_joins", lambda client, table, last: Report())
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: True)
    load.apply_new_renames(_Loader(tmp_path, _Client()), apply=True, today=TODAY)
    assert renamer.instances[0].apply is True


def test_a_stopped_load_is_finished_before_rows_move_and_the_joins_are_checked_after(tmp_path, monkeypatch):
    order = []
    moved = SimpleNamespace(date=date(2026, 11, 27))
    result = SimpleNamespace(table="sep", status=price_renames.APPLIED, moved=[moved], rename=NEW)
    monkeypatch.setattr(price_renames, "PriceRenamer", _Renamer)
    monkeypatch.setattr(price_renames, "report", lambda results, applied, limit=25: "report")
    monkeypatch.setattr(_Renamer, "run", lambda self, renames=None, tickers=None: order.append("move") or [result])
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: True)
    monkeypatch.setattr(load, "rename_step_summary", lambda results, applied, window: "")
    monkeypatch.setattr(load, "finish_open_runs", lambda client, table, check: order.append(f"finish {table}") or Report())
    monkeypatch.setattr(load, "check_joins", lambda client, table, last: order.append((table, last)) or Report(
        new_breaks=["MERCQ 2026-11-30"] if last else []))
    monkeypatch.setattr(load, "check_recent", lambda client, table: Report(
        open_breaks=["MERCQ 2026-11-30"] if table == "sep" else []))
    loader = _Loader(tmp_path, _Client())
    load.apply_new_renames(loader, apply=True, today=TODAY)
    assert order == ["finish sep", "finish sfp", "move", ("sep", {"MERCQ": date(2026, 11, 27)}), ("sfp", {})]
    assert {t: r.problems for t, r in load.price_problems(loader).items()} == {"sep": ["MERCQ 2026-11-30"]}
    order.clear()
    load.apply_new_renames(loader, today=TODAY)
    assert order == ["move"], "read-only: nothing is finished or checked"


def test_no_recent_renames_downloads_nothing(tmp_path, renamer):
    loader = _Loader(tmp_path, _Client())
    assert load.apply_new_renames(loader, today=date(2027, 6, 1)) == []
    assert loader.calls == [] and renamer.instances[0].runs == []


def test_a_failed_load_stops_before_the_renames_and_says_rows_were_loading(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: False)
    # Nothing logged yet: both recent renames' new symbols are fetched.
    with pytest.raises(load.RenameStepError, match="loading SHARADAR_SEP_ECHO_MERCQ.csv into sep failed") as err:
        load.apply_new_renames(_Loader(tmp_path, _Client()), today=TODAY)
    assert err.value.inserted is True
    assert renamer.instances[0].runs == []


def test_a_failed_download_is_a_step_error_before_any_row_loads(tmp_path, renamer, monkeypatch):
    loader = _Loader(tmp_path, _Client())
    loader.download_data = MagicMock(side_effect=RuntimeError("Read timed out"))
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: pytest.fail("nothing to load"))
    with pytest.raises(load.RenameStepError, match="Read timed out") as err:
        load.apply_new_renames(loader, today=TODAY)
    assert err.value.inserted is False
    assert load.rename_step_failure_exits(err.value, applied=False) is False, "populate still runs"
    assert load.rename_step_failure_exits(err.value, applied=True) is True


def test_a_renamer_query_error_is_a_step_error(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: True)
    monkeypatch.setattr(_Renamer, "run", lambda self, renames=None, tickers=None: (_ for _ in ()).throw(
        RuntimeError("Code: 241. MEMORY_LIMIT_EXCEEDED")))
    loader = _Loader(tmp_path, _Client(first={("sep", "MERCQ"): date(2021, 9, 30), ("sep", "ECHO"): date(2008, 1, 2)}))
    with pytest.raises(load.RenameStepError, match="MEMORY_LIMIT_EXCEEDED") as err:
        load.apply_new_renames(loader, today=TODAY)
    assert err.value.inserted is False, "read-only, and nothing was fetched"


def test_a_symbol_is_fetched_once(tmp_path, renamer, monkeypatch):
    # MERCQ already has stored rows from before its rename (an earlier night's
    # fetch): nothing is downloaded again, though the rename is not logged.
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: pytest.fail("nothing to load"))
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
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: pytest.fail("nothing to load"))
    sep_only = SimpleNamespace(date=NEW.date, old=NEW.old, new=NEW.new)
    loader = _Loader(tmp_path, _Client(logged=[LOGGED, sep_only]))
    load.apply_new_renames(loader, today=TODAY)
    assert loader.calls == []
    assert renamer.instances[0].runs[0][0] == [LOGGED, NEW]


def test_an_empty_download_warns(tmp_path, renamer, monkeypatch, caplog):
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: pytest.fail("nothing to load"))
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
    base = dict(no_renames=False, download=True, tickers=None, years=None, tables=None, start_date=None, end_date=None)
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


@pytest.mark.parametrize(
    "overrides, failed, why_not",
    [
        ({}, [], ""),
        ({"no_renames": True}, [], ""),
        ({"tables": ["actions", "tickers"]}, [], "it isn\'t a full daily load: it has --tables"),
        ({"tickers": ["IESC"]}, [], "it isn\'t a full daily load: it has --tickers"),
        ({"years": "5"}, [], "it isn\'t a full daily load: it has --years"),
        ({"start_date": "2026-11-01"}, [], "it isn\'t a full daily load: it has --start-date"),
        ({"end_date": "2026-11-30"}, [], "it isn\'t a full daily load: it has --end-date"),
        ({"download": False}, [], "nothing was downloaded"),
        ({}, ["EVENTS", "SF1"], "the download of EVENTS and SF1 failed"),
    ],
)
def test_only_a_full_successful_download_builds_ticker_identity(overrides, failed, why_not):
    assert load.ticker_identity_not_due(_args(**overrides), failed) == why_not


def _recorded(loader):
    path = loader.data_dir / load.WINDOWS_FETCHED
    return json.loads(path.read_text()) if path.exists() else None


def test_a_fetched_window_is_recorded_even_if_the_rename_then_fails(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: True)
    loader = _Loader(tmp_path, _Client(), rows={"SEP": 1, "SFP": 1})
    # ECHO was asked for too, and nothing was served for it. NA is a symbol, not a missing value.
    loader.served = {"SEP": ["MERCQ"], "SFP": ["NA"]}
    (tmp_path / load.WINDOWS_FETCHED).write_text('{"MERCQ": "2026-11-01", "WAIT": "2026-11-02"}')
    monkeypatch.setattr(renamer, "run", MagicMock(side_effect=RuntimeError("Read timed out")))
    with pytest.raises(load.RenameStepError):
        load.apply_new_renames(loader, today=TODAY)
    assert _recorded(loader) == {"MERCQ": TODAY.isoformat(), "NA": TODAY.isoformat(), "WAIT": "2026-11-02"}


def test_a_window_that_did_not_load_is_not_recorded(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: False)
    loader = _Loader(tmp_path, _Client())
    loader.served = {"SEP": ["MERCQ"]}
    with pytest.raises(load.RenameStepError):
        load.apply_new_renames(loader, today=TODAY)
    assert _recorded(loader) is None


def test_a_window_is_recorded_as_it_loads_so_a_later_download_that_fails_does_not_lose_it(tmp_path, renamer, monkeypatch):
    """The next night has the rows, so it doesn't fetch the symbol again."""
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: True)
    loader = _Loader(tmp_path, _Client(), rows={"SEP": 1})  # no SFP: its download raises
    loader.served = {"SEP": ["MERCQ"]}
    with pytest.raises(load.RenameStepError):
        load.apply_new_renames(loader, today=TODAY)
    assert _recorded(loader) == {"MERCQ": TODAY.isoformat()}


def test_a_fundamentals_window_is_recorded_as_it_loads(tmp_path, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: True)
    monkeypatch.setattr(load, "fundamentals_symbols_to_fetch", lambda *_: ["ECHO"])
    first = fundamentals_renames.COVERED_TABLES[0].name.upper()
    loader = _Loader(tmp_path, _Client(), rows={first: 1})  # the second table's download raises
    loader.served = {first: ["ECHO"]}
    with pytest.raises(RuntimeError, match="the download of .* for ECHO failed"):
        load.fetch_renamed_fundamentals(loader, MagicMock(), TODAY)
    assert _recorded(loader) == {"ECHO": TODAY.isoformat()}


def test_a_later_recorded_day_is_not_replaced_by_an_earlier_one(tmp_path, renamer, monkeypatch):
    monkeypatch.setattr(load, "load_price_file", lambda loader, path, table: True)
    loader = _Loader(tmp_path, _Client(), rows={"SEP": 1, "SFP": 0})
    loader.served = {"SEP": ["MERCQ", "ECHO"]}
    (tmp_path / load.WINDOWS_FETCHED).write_text('{"MERCQ": "2026-12-05", "ECHO": "2026-11-30"}')
    load.apply_new_renames(loader, today=TODAY)
    assert _recorded(loader) == {"MERCQ": "2026-12-05", "ECHO": "2026-12-02"}


def test_the_fundamentals_fetch_is_recorded_too(tmp_path, monkeypatch):
    monkeypatch.setattr(load, "load_single_csv", lambda path, table: True)
    monkeypatch.setattr(load, "fundamentals_symbols_to_fetch", lambda *_: ["MERCQ", "ECHO"])
    tables = [t.name.upper() for t in fundamentals_renames.COVERED_TABLES]
    loader = _Loader(tmp_path, _Client(), rows={**dict.fromkeys(tables, 0), "DAILY": 1})
    loader.served = {"DAILY": ["ECHO"], "SF1": ["MERCQ"]}  # SF1's count is 0, so its file was not loaded
    load.fetch_renamed_fundamentals(loader, MagicMock(), TODAY)
    assert _recorded(loader) == {"ECHO": TODAY.isoformat()}


BUILT = {"rows": 49000, "securities": 21000, "windows_fetched": 3, "carried_on": 30, "not_kept": {}}


def test_the_recorded_windows_are_cleared_only_after_the_build(tmp_path, monkeypatch, capsys):
    loader = _Loader(tmp_path, _Client())
    (tmp_path / load.WINDOWS_FETCHED).write_text('{"MERCQ": "2026-11-01", "ZZZ": "2026-11-02"}')
    build = MagicMock(side_effect=RuntimeError("Memory limit exceeded"))
    monkeypatch.setattr(ticker_identity, "build_in_own_process", build)
    monkeypatch.setattr(load.app_config, "mode", "prod")
    assert load.build_ticker_identity(loader, today=TODAY) is False
    assert "TICKER IDENTITY FAILED: Memory limit exceeded" in capsys.readouterr().out
    assert _recorded(loader) == {"MERCQ": "2026-11-01", "ZZZ": "2026-11-02"}

    build.side_effect, build.return_value = None, {**BUILT, "not_kept": {"ZZZ": "2026-11-02"}}
    assert load.build_ticker_identity(loader, today=TODAY) is True
    assert build.call_args.args == ("prod", TODAY, {"MERCQ": "2026-11-01", "ZZZ": "2026-11-02"})
    assert capsys.readouterr().out == (
        "TICKER IDENTITY: 49,000 rows for 21,000 securities; 30 with prices after their last price in TICKERS; "
        "3 with a fetched window\n"
    )
    assert _recorded(loader) == {"ZZZ": "2026-11-02"}, "a fetch with no row waits for the next build"

    build.return_value = BUILT
    assert load.build_ticker_identity(loader, today=TODAY) is True
    assert _recorded(loader) is None


def _run_main(monkeypatch, argv, step, *, load_ok=True, fundamentals=None):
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
        patch("sigmarail.load.apply_fundamentals_renames", fundamentals or MagicMock(return_value=[])),
    ):
        code = load.main()
    order = [c[0] for c in calls.mock_calls if c[0] in ("loader.load_csv_files", "step", "loader.backup_csv_files")]
    return code, order


DAILY = ["--download", "--tables", "ACTIONS", "--no-heal", "--backup"]


def test_the_daily_load_runs_the_rename_step_read_only_after_the_load_and_before_the_backup(monkeypatch):
    step = MagicMock(return_value=[])
    code, order = _run_main(monkeypatch, DAILY, step)
    assert code == 0 and order == ["loader.load_csv_files", "step", "loader.backup_csv_files"]
    assert step.call_args.kwargs == {"apply": False}
    step = MagicMock(return_value=[])
    assert _run_main(monkeypatch, [*DAILY, "--apply-renames"], step)[0] == 0
    assert step.call_args.kwargs["apply"] is True


def test_a_dated_load_does_not_build_ticker_identity_and_says_why(monkeypatch, capsys):
    build = MagicMock()
    monkeypatch.setattr(ticker_identity, "build_in_own_process", build)
    argv = ["--download", "--no-heal", "--start-date", "2026-11-01", "--end-date", "2026-11-30"]
    assert _run_main(monkeypatch, argv, MagicMock(return_value=[]))[0] == 0
    build.assert_not_called()
    assert (
        "TICKER IDENTITY: not built, because it isn't a full daily load: it has --start-date and --end-date\n"
        in capsys.readouterr().out
    )


def test_a_build_that_runs_over_is_stopped_and_the_load_finishes(tmp_path, monkeypatch, capsys):
    """The database takes the connection and never answers, so no limit of the server's can end the build."""
    monkeypatch.setattr(load, "windows_fetched", lambda loader: {})
    with socket.create_server(("127.0.0.1", 0)) as silent:
        # An empty folder for the config, and a password and key, so that no stored credential is looked up.
        for name, value in {
            "HOME": tmp_path, "SHARADAR_API_KEY": "none", "DATABASE_HOST": "127.0.0.1", "DATABASE_USER": "nobody",
            "DATABASE_HTTP_PORT": silent.getsockname()[1], "DATABASE_PASSWORD": "none", "DATABASE_NAME": "none",
        }.items():
            monkeypatch.setenv(f"SIGMARAIL_{name}", str(value))
        monkeypatch.setattr(ticker_identity, "BUILD_SECONDS", 6)
        begun = time.monotonic()
        code, steps = _run_main(monkeypatch, ["--download", "--backup"], MagicMock(return_value=[]))
        took = time.monotonic() - begun
        silent.settimeout(1)
        silent.accept()  # the build had connected: it was not stopped before it began
    assert code == 0 and steps[-1] == "loader.backup_csv_files"
    assert "TICKER IDENTITY FAILED: the build was stopped after 6 seconds" in capsys.readouterr().out
    assert 6 <= took < 20
    assert multiprocessing.active_children() == []


def test_ticker_identity_is_built_after_the_renames_and_the_price_check_and_never_fails_the_load(monkeypatch):
    table = MagicMock(side_effect=RuntimeError("Memory limit exceeded"))
    monkeypatch.setattr(ticker_identity, "build_in_own_process", table)
    monkeypatch.setattr(load, "windows_fetched", lambda loader: {})
    order = MagicMock()
    order.fundamentals.return_value, order.check.return_value = [], {}
    build = MagicMock(side_effect=load.build_ticker_identity)
    order.attach_mock(build, "build")
    monkeypatch.setattr(load, "build_ticker_identity", build)
    monkeypatch.setattr(load, "price_problems", order.check)
    step = MagicMock(return_value=[])
    code, steps = _run_main(monkeypatch, ["--download", "--backup"], step, fundamentals=order.fundamentals)
    called = [c[0] for c in order.mock_calls]
    assert [name for name in called if name in ("fundamentals", "check", "build")] == ["fundamentals", "check", "build"]
    table.assert_called_once()
    assert code == 0 and steps[-1] == "loader.backup_csv_files"
    build.reset_mock()
    assert _run_main(monkeypatch, DAILY, step)[0] == 0
    build.assert_not_called()


def test_a_price_break_or_a_held_ticker_is_reported_and_does_not_stop_the_other_tickers_night(monkeypatch, capsys):
    monkeypatch.setattr(ticker_identity, "build_in_own_process", MagicMock(return_value=BUILT))
    monkeypatch.setattr(load, "windows_fetched", lambda loader: {})
    monkeypatch.setattr(load, "price_problems", lambda loader: {"sep": Report(held=["XYZ before 2021-12-20: held"], new_breaks=["ABC 2021-12-20"])})
    code, steps = _run_main(monkeypatch, ["--download", "--backup"], MagicMock(return_value=[]))
    assert (code, steps[-1]) == (0, "loader.backup_csv_files")
    out = capsys.readouterr().out
    assert "PRICE CHECK: these tickers need a person." in out
    assert "HELD, older rows not changed, 1 ticker(s): XYZ before 2021-12-20: held" in out
    assert "NEW PRICE BREAKS, 1: ABC 2021-12-20" in out
    assert "PRICE CHECK SUMMARY: 2 ticker(s) need a person: ABC, XYZ" in out.splitlines()  # daily-update.sh reads this line
    # --no-heal skips the check, never the rescaling, which is part of loading a file.
    assert _run_main(monkeypatch, ["--download", "--backup", "--no-heal"], MagicMock(return_value=[]))[0] == 0
    assert "PRICE CHECK" not in capsys.readouterr().out


def test_a_price_check_that_fails_is_in_the_summary_line(monkeypatch, capsys):
    monkeypatch.setattr(ticker_identity, "build_in_own_process", MagicMock(return_value=BUILT))
    monkeypatch.setattr(load, "windows_fetched", lambda loader: {})
    monkeypatch.setattr(load, "price_problems", MagicMock(side_effect=RuntimeError("Memory limit exceeded")))
    assert _run_main(monkeypatch, ["--download", "--backup"], MagicMock(return_value=[]))[0] == 0
    assert "PRICE CHECK SUMMARY: the check itself failed: see the load's output" in capsys.readouterr().out.splitlines()


def test_the_fundamentals_step_follows_the_price_step_under_the_same_switches(monkeypatch, capsys):
    prices, stored = MagicMock(return_value=[]), MagicMock(return_value=[])
    assert _run_main(monkeypatch, [*DAILY, "--apply-renames"], prices, fundamentals=stored)[0] == 0
    assert stored.call_args.kwargs == {"apply": True}
    stored = MagicMock(return_value=[])
    assert _run_main(monkeypatch, [*DAILY, "--no-renames"], prices, fundamentals=stored)[0] == 0
    stored.assert_not_called()
    failed_prices = MagicMock(side_effect=load.RenameStepError("loading failed", inserted=True))
    assert _run_main(monkeypatch, DAILY, failed_prices, fundamentals=stored)[0] == 1
    stored.assert_not_called()
    # A failure stops populate only when rows had started to change, whatever the switch:
    # the step can be read-only under --apply-renames.
    for inserted, code in ((False, 0), (True, 1)):
        stored = MagicMock(side_effect=load.RenameStepError("Read timed out", inserted=inserted))
        assert _run_main(monkeypatch, [*DAILY, "--apply-renames"], prices, fundamentals=stored)[0] == code
        assert "FUNDAMENTALS RENAME STEP FAILED: Read timed out" in capsys.readouterr().out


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
