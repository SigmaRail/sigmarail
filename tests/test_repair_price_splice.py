"""The one-time repair of missed restatements (#394), on synthetic data."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

import sigmarail.repair_price_splice as repair_mod
from sigmarail.splice_price_history import SpliceFactor


class _Client:
    def __init__(self):
        self.queries, self.commands = [], []

    def query(self, sql, parameters=None):
        self.queries.append(sql)
        if "FROM actions" in sql:
            return SimpleNamespace(result_rows=[("LAB",), ("MSFT",), ("VTI",)])
        if "SELECT DISTINCT ticker FROM sep" in sql:
            return SimpleNamespace(result_rows=[("LAB",), ("MSFT",)])
        if "SELECT DISTINCT ticker FROM sfp" in sql:
            return SimpleNamespace(result_rows=[("VTI",)])
        raise AssertionError(sql)

    def command(self, sql):
        self.commands.append(sql)


class _Loader:
    def __init__(self, data_dir: Path):
        self.client, self.data_dir, self.downloads = _Client(), data_dir, []

    def download_data(self, table_name, start_date=None, end_date=None, incremental=True, *, years=None, tickers=None):
        assert incremental is False
        self.downloads.append((table_name, tuple(tickers), Path(self.data_dir)))
        path = Path(self.data_dir) / f"SHARADAR_{table_name}_{'_'.join(tickers)}.csv"
        path.write_text("ticker,date,close,closeadj\n", encoding="utf-8")
        return path, 10, None


LAB = SpliceFactor("LAB", "2021-12-06", px_factor=35.0, tr_factor=35.0)


def test_actions_select_splits_dividends_and_spinoffs_since_the_date():
    client = _Client()
    assert repair_mod.restated_tickers(client, date(2026, 11, 20)) == ["LAB", "MSFT", "VTI"]
    sql = client.queries[0]
    for action in ("'split'", "'dividend'", "'spinoff'", "'spinoffdividend'", "'adrratiosplit'"):
        assert action in sql
    assert "date >= toDate('2026-11-20')" in sql
    assert repair_mod.stored_tickers(client, "sep", ["LAB", "MSFT", "VTI"]) == ["LAB", "MSFT"]


def test_dry_run_downloads_to_a_folder_the_nightly_does_not_read_and_writes_nothing(tmp_path, monkeypatch):
    loader = _Loader(tmp_path)
    monkeypatch.setattr(repair_mod, "factors_for_csv", lambda client, table, path: ([LAB], ["OLDX"]) if table == "sep" else ([], []))
    monkeypatch.setattr(repair_mod, "apply_factors_with_hold", lambda *a, **k: pytest.fail("dry run spliced"))
    monkeypatch.setattr(repair_mod, "_load", lambda *a, **k: pytest.fail("dry run loaded"))
    results = repair_mod.repair(loader, {"sep": ["LAB", "MSFT"], "sfp": ["VTI"]}, apply=False, batch_size=1)
    assert [(r.table, r.tickers) for r in results] == [("sep", ["LAB"]), ("sep", ["MSFT"]), ("sfp", ["VTI"])]
    assert loader.client.commands == []
    assert loader.data_dir == tmp_path, "the loader's data root is restored"
    assert all(d != tmp_path and d.parent == tmp_path for _, _, d in loader.downloads)
    assert not list(tmp_path.glob("SHARADAR_*")), "nothing the nightly load would pick up"
    text = repair_mod.report(results, applied=False)
    assert "sep: 2 ticker(s) in 2 batch(es)" in text and "would apply 2 factor(s)" in text
    assert "LAB" in text and "px=35.000000" in text
    assert "NO OVERLAP (not spliced; older bars keep the previous basis) 2: OLDX, OLDX" in text


def test_apply_splices_each_batch_before_loading_it(tmp_path, monkeypatch):
    loader = _Loader(tmp_path)
    order = []
    monkeypatch.setattr(repair_mod, "factors_for_csv", lambda client, table, path: ([LAB], []) if "LAB" in path.name else ([], []))
    monkeypatch.setattr(repair_mod, "apply_factors_with_hold", lambda client, table, f, **k: order.append(("splice", table)) or 1)
    monkeypatch.setattr(repair_mod, "_load", lambda path, data_dir, table: order.append(("load", path.name)) or True)
    results = repair_mod.repair(loader, {"sep": ["LAB", "MSFT"]}, apply=True, batch_size=1)
    assert order == [("splice", "sep"), ("load", "SHARADAR_SEP_LAB.csv"), ("load", "SHARADAR_SEP_MSFT.csv")]
    assert [(r.spliced, r.loaded) for r in results] == [(True, True), (False, True)]


def test_a_spliced_batch_that_fails_to_load_stops_and_says_to_load_not_splice(tmp_path, monkeypatch):
    loader = _Loader(tmp_path)
    monkeypatch.setattr(repair_mod, "factors_for_csv", lambda client, table, path: ([LAB], []))
    monkeypatch.setattr(repair_mod, "apply_factors_with_hold", lambda *a, **k: 1)
    monkeypatch.setattr(repair_mod, "_load", lambda *a, **k: False)
    with pytest.raises(RuntimeError, match="Do not splice it again.*--load-file .*SHARADAR_SEP_LAB.csv --table sep"):
        repair_mod.repair(loader, {"sep": ["LAB", "MSFT"]}, apply=True, batch_size=1)


def test_factors_for_csv_reports_tickers_without_a_stored_overlap_row(tmp_path, monkeypatch):
    csv = tmp_path / "SHARADAR_SEP_x.csv"
    csv.write_text(
        "ticker,date,close,closeadj\nLAB,2021-12-06,700.0,700.0\nLAB,2021-12-07,701.0,701.0\n"
        "NEWX,2023-01-03,5.0,5.0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(repair_mod, "fetch_ch_overlap_rows", lambda c, t, pairs: [("LAB", "2021-12-06", 20.0, 20.0)])
    factors, missing = repair_mod.factors_for_csv(object(), "sep", csv)
    assert [(f.ticker, round(f.px_factor, 6)) for f in factors] == [("LAB", 35.0)]
    assert missing == ["NEWX"]


def _prepare_work_dir(data_dir: Path, name: str) -> Path:
    """A folder below the data root that both this process and the test ClickHouse can use.

    The test ClickHouse takes ownership of the data root (its user_files) at startup, so
    the folder is made inside the container when this process may not create it.
    """
    import os
    import subprocess

    work = data_dir / name
    try:
        work.mkdir(parents=True, exist_ok=True)
    except PermissionError:
        container = os.environ["SIGMARAIL_TEST_CLICKHOUSE_CONTAINER"]
        files = os.environ.get("SIGMARAIL_TEST_CLICKHOUSE_USER_FILES", "/var/lib/clickhouse/user_files")
        subprocess.run(
            ["docker", "exec", "--user", "0", container, "sh", "-c",
             f"mkdir -p {files}/{name} && chmod 777 {files}/{name}"],
            check=True, capture_output=True,
        )
    return work


@pytest.mark.integration
def test_repair_on_clickhouse_splices_loads_and_a_second_pass_finds_nothing(global_client):
    """Real ClickHouse: >100 monthly partitions of old-basis history, a 1:35 restated window."""
    import csv
    import shutil
    from datetime import datetime, timedelta
    from uuid import uuid4

    from sigmarail.load import DataLoader
    from sigmarail.price_renames import month_chunks

    client = global_client
    database = client.query("SELECT currentDatabase()").result_rows[0][0]
    assert database == "sigmarail_test", f"Refusing integration test against {database!r}"
    ticker = f"ZZ{uuid4().hex[:8].upper()}"
    data_dir = Path(DataLoader().data_dir)
    work = _prepare_work_dir(data_dir, f"repair-394-test-{ticker.lower()}")

    days, d = [], date(1997, 12, 31)
    while d <= date(2026, 12, 4):
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    edge = date(2021, 12, 6)
    cols = ["ticker", "date", "open", "high", "low", "close", "volume", "closeadj", "closeunadj", "lastupdated"]
    stored = [[ticker, d, 0.7, 0.8, 0.6, 0.7, 3500.0, 0.7, 0.7, datetime(2026, 11, 26)] for d in days]

    class Loader:
        def __init__(self):
            self.client, self.data_dir, self.dirs = client, data_dir, []

        def download_data(self, table_name, start_date=None, end_date=None, incremental=True, *, years=None, tickers=None):
            assert (table_name, incremental, list(tickers)) == ("SEP", False, [ticker])
            self.dirs.append(Path(self.data_dir))
            path = Path(self.data_dir) / f"SHARADAR_SEP_{ticker}.csv"
            with path.open("w", newline="", encoding="utf-8") as fh:
                out = csv.writer(fh)
                out.writerow(cols)
                for day in days:
                    if day >= edge:  # the vendor's served window, on the post-split basis
                        out.writerow([ticker, day.isoformat(), 24.5, 28.0, 21.0, 24.5, 100.0, 24.5, 0.7,
                                      "2026-12-04 23:59:59"])
            return path, sum(1 for day in days if day >= edge), None

    try:
        for chunk in month_chunks(stored, lambda row: row[1]):
            client.insert("sep", chunk, column_names=cols)
        loader = Loader()
        (result,) = repair_mod.repair(loader, {"sep": [ticker]}, apply=True, work_dir=work)

        assert loader.dirs == [work] and loader.data_dir == data_dir, "downloaded below the root; root restored"
        assert [(f.ticker, f.splice_date, round(f.px_factor, 9)) for f in result.factors] == [
            (ticker, edge.isoformat(), 35.0)]
        assert result.spliced and result.loaded and result.no_overlap == []

        def scalar(sql):
            return client.query(sql).result_rows[0][0]

        where = f"FROM sep FINAL WHERE ticker = '{ticker}'"
        assert scalar(f"SELECT count() {where}") == len(days)
        assert scalar(
            f"SELECT count() {where} AND abs(close - 24.5) < 1e-9 AND abs(open - 24.5) < 1e-9 "
            "AND abs(high - 28.0) < 1e-9 AND abs(low - 21.0) < 1e-9 AND abs(volume - 100.0) < 1e-6 "
            "AND abs(closeadj - 24.5) < 1e-9 AND closeunadj = 0.7"
        ) == len(days), "older bars scaled once, the window loaded, closeunadj untouched"

        factors, missing = repair_mod.factors_for_csv(client, "sep", result.csv)
        assert factors == [] and missing == [], "a second pass has nothing to splice"
    finally:
        client.command(f"ALTER TABLE sep DELETE WHERE ticker = '{ticker}' SETTINGS mutations_sync = 2")
        shutil.rmtree(work, ignore_errors=True)


def test_test_mode_infile_path_keeps_the_folder_below_the_data_root(tmp_path, monkeypatch):
    import sigmarail.database as db

    monkeypatch.setattr(db.app_config, "mode", "test")
    # The data config is cached for the session; patch the reader, not the environment.
    monkeypatch.setattr(db, "get_data_config", lambda: SimpleNamespace(root=str(tmp_path)))
    monkeypatch.setenv("SIGMARAIL_TEST_CLICKHOUSE_CONTAINER", "abc123")
    monkeypatch.setenv("SIGMARAIL_TEST_CLICKHOUSE_USER_FILES", "/var/lib/clickhouse/user_files")
    nested = tmp_path / "repair-394-x" / "SHARADAR_SEP_LAB.csv"
    assert db._infile_path_for_csv_load(str(nested)) == "/var/lib/clickhouse/user_files/repair-394-x/SHARADAR_SEP_LAB.csv"
    top = tmp_path / "SHARADAR_SEP_2024-12-31.csv"
    assert db._infile_path_for_csv_load(str(top)) == "/var/lib/clickhouse/user_files/SHARADAR_SEP_2024-12-31.csv"
    assert db._infile_path_for_csv_load("/elsewhere/SHARADAR_SEP_x.csv") == "/var/lib/clickhouse/user_files/SHARADAR_SEP_x.csv"
