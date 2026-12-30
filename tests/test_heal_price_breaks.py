"""The one heal after a sep/sfp load: measured at each ticker's oldest loaded row, writing only older rows."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

import sigmarail.load as load
import pytest

from sigmarail.heal_price_breaks import (
    Seam,
    downloads,
    edge_rows,
    edges_in_downloads,
    heal,
    heal_load_edges,
    load_edges,
    measure,
)
from tests.support.ticker_gate import raw_table_ddl


def _edge(ticker="ABC", *, close, closeadj, closeunadj, pclose, padj, pcu, div=0.0, structural=False, lu="2026-11-09", plu="2024-08-05"):
    return dict(
        ticker=ticker, date="2021-09-30", close=close, closeadj=closeadj, closeunadj=closeunadj, lu=lu,
        pclose=pclose, padj=padj, pcu=pcu, plu=plu, div=div, structural=structural,
    )


def test_a_one_for_thirty_restatement_left_unspliced_is_a_seam_with_the_splice_factors():
    # New basis from 09-30 is 30x the old one; closeunadj is untouched.
    rows = pd.DataFrame([_edge(close=301.5, closeadj=301.5, closeunadj=10.05, pclose=10.04, padj=10.04, pcu=10.04)])
    seams, skipped = measure(rows)
    assert skipped == []
    assert len(seams) == 1
    s = seams[0]
    assert abs(s.px - 30.0) < 1e-9
    assert abs(s.r - 1.0) < 1e-9
    assert s.seam_lastupdated
    f = s.factor()
    assert (f.ticker, f.splice_date) == ("ABC", "2021-09-30")
    assert abs(f.tr_factor - 30.0) < 1e-9


def test_a_dividend_explained_by_actions_is_not_a_seam():
    # closeadj/close drops by exactly the dividend over the prior unadjusted close.
    prev_ratio = 0.98
    rows = pd.DataFrame([_edge(close=50.0, closeadj=50.0, closeunadj=50.0, pclose=50.0, padj=50.0 * prev_ratio,
                               pcu=50.0, div=50.0 * (1 - prev_ratio))])
    assert measure(rows) == ([], [])


def test_a_dividend_restated_into_closeadj_but_not_older_rows_is_a_seam_with_r_off_one():
    rows = pd.DataFrame([_edge(close=50.0, closeadj=49.0, closeunadj=50.0, pclose=50.0, padj=50.0, pcu=50.0)])
    (s,), _ = measure(rows)
    assert abs(s.px - 1.0) < 1e-12
    assert abs(s.r - 0.98) < 1e-12
    assert abs(s.factor().tr_factor - 0.98) < 1e-12


def test_a_day_with_a_split_is_skipped_not_healed():
    rows = pd.DataFrame([_edge(close=10.0, closeadj=10.0, closeunadj=10.0, pclose=40.0, padj=40.0, pcu=40.0, structural=True)])
    assert measure(rows) == ([], [("ABC", "2021-09-30")])


def test_a_split_missing_from_actions_is_skipped_not_healed():
    # A 1-for-6 reverse split the actions table does not carry yet: closeunadj
    # jumps six-fold while close is continuous. Scaling earlier rows would break close.
    rows = pd.DataFrame([_edge(close=1.911, closeadj=1.911, closeunadj=1.911, pclose=1.992, padj=1.992, pcu=0.332)])
    assert measure(rows) == ([], [("ABC", "2021-09-30")])


def test_price_rounding_on_a_low_priced_stock_is_not_a_seam():
    rows = pd.DataFrame([_edge(close=0.101, closeadj=0.101, closeunadj=0.1, pclose=0.1, padj=0.1, pcu=0.1)])
    assert measure(rows) == ([], [])


def test_heal_writes_every_seam_in_one_rescale(tmp_path):
    seams = [Seam("ABC", "2021-12-20", 30.0, 1.0, True), Seam("XYZ", "2023-06-12", 0.5, 1.01, False)]
    calls = []
    with patch("sigmarail.heal_price_breaks.apply_factors_with_hold",
               side_effect=lambda client, table, factors, **kw: calls.append((table, factors, kw)) or 1):
        assert heal(MagicMock(), "sep", seams, hold_dir=tmp_path) == 1
    ((table, factors, kw),) = calls
    assert table == "sep" and kw == {"hold_dir": tmp_path, "target": None}
    assert [(f.ticker, f.splice_date) for f in factors] == [("ABC", "2021-12-20"), ("XYZ", "2023-06-12")]
    assert abs(factors[1].tr_factor - 0.505) < 1e-12


def test_a_ticker_with_two_edges_is_refused_before_anything_is_written(tmp_path):
    seams = [Seam("ABC", "2021-12-20", 30.0, 1.0, True), Seam("ABC", "2022-01-03", 2.0, 1.0, True)]
    with patch("sigmarail.heal_price_breaks.apply_factors_with_hold") as write:
        with pytest.raises(ValueError, match="more than one edge"):
            heal(MagicMock(), "sep", seams, hold_dir=tmp_path)
    write.assert_not_called()


def _csv(path, rows):
    path.write_text("ticker,date,close\n" + "".join(f"{t},{d},1\n" for t, d in rows), encoding="utf-8")
    return path


def test_each_tickers_edge_is_its_oldest_row_across_the_loads_downloads(tmp_path):
    # The nightly download, a bulk-file reload and the rename fetch all count.
    _csv(tmp_path / "SHARADAR_SEP_2026-12-18.csv", [("abc", "2026-12-18"), ("XYZ", "2026-12-18")])
    _csv(tmp_path / "SHARADAR_SEP_bulk.csv", [("ABC", "2021-12-20"), ("ABC", "2022-01-03")])
    _csv(tmp_path / "SHARADAR_SEP_MERCQ.csv", [("MERCQ", "2023-06-12"), ("MERCQ", "2023-06-13")])
    (tmp_path / "SHARADAR_SEP_empty.csv").write_text("", encoding="utf-8")
    _csv(tmp_path / "SHARADAR_SFP_2026-12-18.csv", [("SPY", "2021-12-20")])
    assert [p.name for p in downloads(tmp_path, "sep")] == [
        "SHARADAR_SEP_2026-12-18.csv", "SHARADAR_SEP_MERCQ.csv", "SHARADAR_SEP_bulk.csv", "SHARADAR_SEP_empty.csv",
    ]
    assert load_edges(downloads(tmp_path, "sep")) == [
        ("ABC", "2021-12-20"), ("MERCQ", "2023-06-12"), ("XYZ", "2026-12-18"),
    ]
    assert edges_in_downloads(tmp_path, ["SEP"]) == {"sep": load_edges(downloads(tmp_path, "sep"))}
    assert edges_in_downloads(tmp_path, ["SEP", "SFP", "ACTIONS"])["sfp"] == [("SPY", "2021-12-20")]
    assert "actions" not in edges_in_downloads(tmp_path, ["ACTIONS"])


def _stored(*, close, closeunadj, pclose, pcu, closeadj=None, padj=None):
    """What edge_rows reads for one edge: the loaded row and the stored row before it."""
    return pd.DataFrame([dict(
        ticker="WORX", date="2026-04-14", close=close, closeadj=closeadj or close, closeunadj=closeunadj,
        lu="2026-12-10", pclose=pclose, padj=padj or pclose, pcu=pcu, plu="2026-10-10", div=0.0, structural=False,
    )])


def test_a_partial_restatement_on_the_same_basis_writes_nothing(tmp_path):
    # The vendor re-sent WORX from 04-14 only; its older rows were already on the same basis.
    client = MagicMock()
    client.query_df.return_value = _stored(close=0.452, closeunadj=0.452, pclose=0.45, pcu=0.45)
    with patch("sigmarail.heal_price_breaks.apply_factors_with_hold") as write:
        assert heal_load_edges(client, "sep", [("WORX", "2026-04-14")], hold_dir=tmp_path) == []
    write.assert_not_called()
    client.command.assert_not_called()
    client.insert.assert_not_called()


def test_a_restatement_on_a_new_basis_scales_only_rows_before_the_edge(tmp_path):
    client = MagicMock()
    client.query_df.return_value = _stored(close=301.5, closeunadj=10.05, pclose=10.04, pcu=10.04)
    with patch("sigmarail.heal_price_breaks.apply_factors_with_hold", return_value=1) as write:
        (seam,) = heal_load_edges(client, "sep", [("WORX", "2026-04-14")], hold_dir=tmp_path)
    ((_, table, (factor,)), kw) = write.call_args
    assert table == "sep" and (factor.ticker, factor.splice_date) == ("WORX", "2026-04-14")
    assert abs(factor.px_factor - 30.0) < 1e-9


def _run_load(monkeypatch, argv, heal_fn, edges, tmp_path):
    loader = MagicMock()
    loader.data_dir = tmp_path
    loader.SHARADAR_TABLES = {"SEP": {"date_field": "lastupdated"}}
    loader.download_data.return_value = (None, 0, None)
    order = []
    loader.load_csv_files.side_effect = lambda **kw: order.append("load") or True
    loader.backup_csv_files.side_effect = lambda: order.append("backup") or True
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", *argv])
    monkeypatch.setattr(load.app_config, "mode", "prod")
    with (
        patch("sigmarail.load.DataLoader", return_value=loader),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
        patch("sigmarail.load.should_check_renames", return_value=True),
        patch("sigmarail.load.apply_new_renames", side_effect=lambda *a, **k: order.append("renames") or []),
        patch("sigmarail.load.apply_fundamentals_renames", return_value=[]),
        patch("sigmarail.load.edges_in_downloads", side_effect=lambda *a, **k: order.append("edges") or edges),
        patch("sigmarail.load.heal_load_edges",
              side_effect=lambda *a, **k: order.append("heal") or heal_fn(*a, **k)),
    ):
        return load.main(), order


def test_the_heal_runs_once_after_the_load_and_the_rename_fetch_and_before_the_backup(monkeypatch, tmp_path):
    heal_fn = MagicMock(return_value=[])
    code, order = _run_load(monkeypatch, ["--tables", "SEP", "--backup"], heal_fn,
                            {"sep": [("ABC", "2021-12-20")], "sfp": []}, tmp_path)
    assert code == 0
    assert order == ["load", "renames", "edges", "heal", "backup"], "a table with no edges is not measured"
    args, kwargs = heal_fn.call_args
    assert args[1:] == ("sep", [("ABC", "2021-12-20")])
    assert kwargs == {"hold_dir": tmp_path / load.HOLD_DIR}


def test_a_failed_heal_fails_the_load_before_the_backup(monkeypatch, capsys, tmp_path):
    heal_fn = MagicMock(side_effect=RuntimeError("Code: 252"))
    code, order = _run_load(monkeypatch, ["--tables", "SEP", "--backup"], heal_fn,
                            {"sep": [("ABC", "2021-12-20")]}, tmp_path)
    assert code == 1, "daily-update.sh does not run populate after a non-zero exit"
    assert order == ["load", "renames", "edges", "heal"]
    assert "POST-LOAD HEAL FAILED: Code: 252" in capsys.readouterr().out


def test_no_heal_skips_it(monkeypatch, tmp_path):
    heal_fn = MagicMock()
    code, order = _run_load(monkeypatch, ["--tables", "SEP", "--no-heal"], heal_fn,
                            {"sep": [("ABC", "2021-12-20")]}, tmp_path)
    assert code == 0 and order == ["load", "renames"]
    heal_fn.assert_not_called()


def test_the_price_watermark_reads_only_the_vendors_midnight_stamps(monkeypatch):
    client = MagicMock()
    client.query.return_value.result_rows = [(None,)]
    monkeypatch.setattr(load, "get_client", lambda: client)
    load.get_incremental_download_params("SEP")
    load.get_incremental_download_params("SF1")
    sep_sql, sf1_sql = (c.args[0] for c in client.query.call_args_list)
    assert sep_sql.endswith(".sep FINAL WHERE lastupdated = toStartOfDay(lastupdated)")
    assert "WHERE" not in sf1_sql


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
def test_a_revised_dividend_or_split_is_read_once_at_its_latest_value():
    """#1421: ``actions`` keeps a revised row beside the first copy until ClickHouse merges them."""
    setup = (
        raw_table_ddl("sep") + raw_table_ddl("actions")
        + "INSERT INTO sep (ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated) VALUES "
        + ", ".join(
            f"('{t}', '{d}', 100, 100, 100, 100, 1000, {adj}, 100, '2026-12-19 00:00:00')"
            for t in ("DIV", "SPL", "TWO") for d, adj in (("2026-06-17", 98), ("2026-06-18", 100)))
        + ";\nSYSTEM STOP MERGES actions;\n"
        # Two loads: DIV's payment and SPL's ratio are revised, TWO's payment is only repeated
        # under the other spelling of no contra ticker.
        + "INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES "
        "('2026-06-18', 'dividend', 'DIV', 'Div', 1.96, 'N/A', 'N/A', '2026-10-05 00:00:00'), "
        "('2026-06-18', 'split', 'SPL', 'Spl', 1.98, 'N/A', 'N/A', '2026-10-05 00:00:00'), "
        "('2026-06-18', 'dividend', 'TWO', 'Two', 2, '', '', '2026-10-05 00:00:00');\n"
        "INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES "
        "('2026-06-18', 'dividend', 'DIV', 'Div', 2, 'N/A', 'N/A', '2026-12-19 00:00:00'), "
        "('2026-06-18', 'split', 'SPL', 'Spl', 2, 'N/A', 'N/A', '2026-12-19 00:00:00'), "
        "('2026-06-18', 'dividend', 'TWO', 'Two', 2, 'N/A', 'N/A', '2026-12-19 00:00:00');\n"
    )

    def query_df(sql):
        out = subprocess.run(
            ["clickhouse", "local", "--multiquery"], input=setup + sql + "\nFORMAT CSVWithNames",
            capture_output=True, text=True, check=True).stdout
        return pd.read_csv(io.StringIO(out), na_values=["\\N"])  # ClickHouse writes NULL as \N

    rows = edge_rows(SimpleNamespace(query_df=query_df), "sep",
                     [(t, "2026-06-18") for t in ("DIV", "SPL", "TWO")])

    assert dict(zip(rows["ticker"], rows["div"])) == {"DIV": 2.0, "SPL": 0.0, "TWO": 2.0}
    # 98 to 100 is the $2 payment on $100, once: no seam. Twice, it would scale DIV's history.
    seams, skipped = measure(rows)
    assert (seams, skipped) == ([], [("SPL", "2026-06-18")])


# Each edge below carries rounding in a part that did not step: 1.00002 in px, 1.0001 in R (#1682).
@pytest.mark.parametrize("edge, px, tr", [
    pytest.param(dict(close=50.001, closeadj=49.00098, closeunadj=50.0, pclose=50.0, padj=50.0, pcu=50.0),
                 1.0, 0.98, id="dividend only"),
    pytest.param(dict(close=20.0, closeadj=20.002, closeunadj=10.0, pclose=10.0, padj=10.0, pcu=10.0),
                 2.0, 2.0, id="price only"),
    pytest.param(dict(close=20.0, closeadj=19.6, closeunadj=10.0, pclose=10.0, padj=10.0, pcu=10.0),
                 2.0, 1.96, id="both"),
])
def test_a_part_within_rounding_scales_by_exactly_one(edge, px, tr):
    ((seam,), skipped) = measure(pd.DataFrame([_edge(**edge)]))
    factor = seam.factor()
    assert skipped == []
    assert factor.px_factor == px, "exact: a rounding error here would rewrite OHLCV"
    if px == tr:
        assert factor.tr_factor == tr, "exact: a price seam moves closeadj by the price step alone"
    else:
        assert factor.tr_factor == pytest.approx(tr, abs=1e-12)


def test_rounding_in_both_parts_is_not_a_seam():
    rows = pd.DataFrame([_edge(close=50.001, closeadj=50.006, closeunadj=50.0, pclose=50.0, padj=50.0, pcu=50.0)])
    assert measure(rows) == ([], [])


class _LocalClickHouse:
    """The client calls a heal makes, run by a real ClickHouse on a folder of its own."""

    def __init__(self, path):
        self.path = path

    def command(self, sql):
        done = subprocess.run(["clickhouse", "local", "--path", str(self.path), "--multiquery"], input=sql,
                              capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
        return done.stdout

    def query_df(self, sql):
        return pd.read_csv(io.StringIO(self.command(sql + "\nFORMAT CSVWithNames")), na_values=["\\N"])

    def query(self, sql):
        return SimpleNamespace(result_rows=[line.split("\t") for line in self.command(sql).splitlines()])


@pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")
def test_a_dividend_heal_leaves_open_high_low_close_and_volume_as_stored(tmp_path):
    client = _LocalClickHouse(tmp_path / "db")
    # One stored row (06-17) and the loaded edge (06-18): close, closeadj, closeunadj of each.
    tickers = {
        "DIV": ((50, 50, 50), (50.001, 49.00098, 50)),   # a dividend, with 1.00002 of rounding in close
        "PRC": ((10, 10, 10), (20, 20.002, 10)),         # a price seam, with 1.0001 of rounding in closeadj
        "NON": ((50, 50, 50), (50.001, 50.006, 50)),     # rounding in both
        "SPL": ((50, 50, 50), (100, 100, 50)),           # a split that day
        "SPN": ((50, 50, 50), (50, 40, 50)),             # a spinoff that day
    }
    rows = []
    for t, (old, edge) in tickers.items():
        for day, (c, adj, cu), lu in (("2026-06-17", old, "2026-06-17"), ("2026-06-18", edge, "2026-12-19")):
            rows.append(f"('{t}', '{day}', 49.37, 51.13, 48.91, {c}, 1234567, {adj}, {cu}, '{lu} 00:00:00')")
    client.command(
        raw_table_ddl("sep") + raw_table_ddl("actions")
        + "INSERT INTO sep (ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated) VALUES "
        + ", ".join(rows) + ";\n"
        "INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES "
        "('2026-06-18', 'split', 'SPL', 'Spl', 2, '', '', '2026-12-19 00:00:00'), "
        "('2026-06-18', 'spinoff', 'SPN', 'Spn', 10, '', '', '2026-12-19 00:00:00');\n"
    )
    dump = "SELECT ticker, date, open, high, low, close, volume, closeunadj, closeadj FROM sep FINAL ORDER BY ticker, date"
    before = {tuple(r[:2]): r[2:] for r in client.query(dump).result_rows}

    seams = heal_load_edges(client, "sep", [(t, "2026-06-18") for t in tickers], hold_dir=tmp_path / "held")

    after = {tuple(r[:2]): r[2:] for r in client.query(dump).result_rows}
    assert [s.ticker for s in seams] == ["DIV", "PRC"]
    div = after.pop(("DIV", "2026-06-17"))
    assert div[:6] == ["49.37", "51.13", "48.91", "50", "1234567", "50"], "a dividend changes closeadj only"
    assert float(div[6]) == pytest.approx(49.0, abs=1e-9)
    assert after.pop(("PRC", "2026-06-17")) == ["98.74", "102.26", "97.82", "20", "617283.5", "10", "20"]
    assert after == {k: before[k] for k in after}, "every other row is as stored"
