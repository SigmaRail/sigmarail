"""Seams a restated sep/sfp window left unspliced are found and healed."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd

import sigmarail.load as load
from sigmarail.heal_price_breaks import Seam, heal, measure, restated_edges_from_csv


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


def test_heal_writes_one_date_at_a_time_newest_first_so_a_ticker_is_never_twice_in_one_write(tmp_path):
    seams = [
        Seam("ABC", "2021-09-30", 30.0, 1.0, True),
        Seam("ABC", "2021-12-02", 2.0, 1.0, True),
        Seam("XYZ", "2021-12-02", 0.5, 1.01, False),
    ]
    calls = []
    with patch("sigmarail.heal_price_breaks.apply_factors_with_hold",
               side_effect=lambda client, table, factors, **kw: calls.append((table, factors, kw)) or 1):
        assert heal(MagicMock(), "sep", seams, hold_dir=tmp_path) == 2
    assert [[f.splice_date for f in c[1]] for c in calls] == [["2021-12-02", "2021-12-02"], ["2021-09-30"]]
    assert all(len({f.ticker for f in c[1]}) == len(c[1]) for c in calls)
    assert calls[0][2]["csv_path"] is None and calls[0][2]["hold_dir"] == tmp_path
    xyz = next(f for f in calls[0][1] if f.ticker == "XYZ")
    assert abs(xyz.tr_factor - 0.505) < 1e-12


def test_restated_edges_are_first_downloaded_dates_already_stored(tmp_path):
    csv = tmp_path / "SHARADAR_SEP_2026-12-16.csv"
    csv.write_text("ticker,date,close\nabc,2021-12-16,1\nabc,2026-12-15,1\nnew,2026-12-15,1\n", encoding="utf-8")
    seen = {}

    def overlap(client, table, pairs):
        seen["pairs"] = sorted(pairs)
        return [("ABC", "2021-12-16", 1.0, 1.0)]

    with patch("sigmarail.splice_price_history.fetch_ch_overlap_rows", side_effect=overlap):
        assert restated_edges_from_csv(MagicMock(), "sep", csv) == [("ABC", "2021-12-16")]
    assert seen["pairs"] == [("ABC", "2021-12-16"), ("NEW", "2026-12-15")]


def _run_load(monkeypatch, argv, heal_fn, edges):
    loader = MagicMock()
    loader.data_dir = Path("/nonexistent")
    loader.SHARADAR_TABLES = {"SEP": {"date_field": "lastupdated"}}
    loader.download_data.return_value = (None, 0, None)
    loader.load_csv_files.return_value = True
    order = []
    loader.load_csv_files.side_effect = lambda **kw: order.append("load") or True
    monkeypatch.setattr(sys, "argv", ["sigmarail-load", *argv])
    monkeypatch.setattr(load.app_config, "mode", "prod")
    with (
        patch("sigmarail.load.DataLoader", return_value=loader),
        patch("sigmarail.load.process_shared_args"),
        patch("sigmarail.load.optimize_tables", return_value=True),
        patch("sigmarail.load._print_event_summary"),
        patch("sigmarail.load.splice_downloaded_price_csvs", return_value={}),
        patch("sigmarail.load.restated_edges_in_downloads",
              side_effect=lambda *a, **k: order.append("edges") or edges),
        patch("sigmarail.load.heal_restated_edges",
              side_effect=lambda *a, **k: order.append("heal") or heal_fn(*a, **k)),
    ):
        return load.main(), order


def test_every_load_heals_restated_edges_after_the_csv_load_even_without_the_splice(monkeypatch):
    heal_fn = MagicMock(return_value=[])
    code, order = _run_load(monkeypatch, ["--tables", "SEP", "--no-renames", "--no-splice"], heal_fn,
                            {"sep": [("ABC", "2021-12-16")]})
    assert code == 0
    assert order == ["edges", "load", "heal"]
    args, kwargs = heal_fn.call_args
    assert args[1:] == ("sep", [("ABC", "2021-12-16")])


def test_a_failed_post_load_heal_fails_the_load(monkeypatch, capsys):
    heal_fn = MagicMock(side_effect=RuntimeError("Code: 252"))
    code, _ = _run_load(monkeypatch, ["--download", "--tables", "SEP", "--no-renames"], heal_fn,
                        {"sep": [("ABC", "2021-12-16")]})
    assert code == 1
    assert "POST-LOAD SEAM HEAL FAILED: Code: 252" in capsys.readouterr().out
