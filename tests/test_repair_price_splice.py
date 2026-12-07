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
    monkeypatch.setattr(repair_mod, "apply_splice_factors", lambda *a, **k: pytest.fail("dry run spliced"))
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
    monkeypatch.setattr(repair_mod, "apply_splice_factors", lambda client, table, f: order.append(("splice", table)) or 1)
    monkeypatch.setattr(repair_mod, "_load", lambda path, data_dir, table: order.append(("load", path.name)) or True)
    results = repair_mod.repair(loader, {"sep": ["LAB", "MSFT"]}, apply=True, batch_size=1)
    assert order == [("splice", "sep"), ("load", "SHARADAR_SEP_LAB.csv"), ("load", "SHARADAR_SEP_MSFT.csv")]
    assert [(r.spliced, r.loaded) for r in results] == [(True, True), (False, True)]


def test_a_spliced_batch_that_fails_to_load_stops_and_says_to_load_not_splice(tmp_path, monkeypatch):
    loader = _Loader(tmp_path)
    monkeypatch.setattr(repair_mod, "factors_for_csv", lambda client, table, path: ([LAB], []))
    monkeypatch.setattr(repair_mod, "apply_splice_factors", lambda *a, **k: 1)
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
