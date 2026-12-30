"""The listing of closes an old heal scaled, and what a re-fetch does to them (#1682)."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.support.ticker_gate import raw_table_ddl

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "list-scaled-closes.py"
_spec = importlib.util.spec_from_file_location("list_scaled_closes", SCRIPT)
listing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(listing)

INSERT = "INSERT INTO sep (ticker, date, open, high, low, close, volume, closeadj, closeunadj, lastupdated) VALUES "


def _bar(ticker, day, close, closeunadj, stamp):
    return f"('{ticker}', '{day}', 1, 1, 1, {close}, 1, 1, {closeunadj}, '{stamp}')"


def _run(sql):
    done = subprocess.run(["clickhouse", "local", "--multiquery"], input=sql, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    return [line.split("\t") for line in done.stdout.splitlines()]


def test_only_closes_no_action_explains_are_listed():
    rows = [
        _bar("BAD", "2026-06-16", 50.5, 50, "2026-12-19 01:27:34"),
        _bar("BAD", "2026-06-17", 101, 100, "2026-12-19 00:00:00"),
        _bar("BAD", "2026-06-18", 50, 50, "2026-12-19 00:00:00"),
        _bar("RND", "2026-06-17", 50.001, 50, "2026-12-19 00:00:00"),   # the vendor's rounding
        _bar("SPL", "2026-06-17", 25, 50, "2026-12-19 00:00:00"),       # before its split
        _bar("SPL", "2026-06-18", 25, 25, "2026-12-19 00:00:00"),
    ]
    setup = (
        raw_table_ddl("sep") + raw_table_ddl("actions") + INSERT + ", ".join(rows) + ";\n"
        "INSERT INTO actions (date, action, ticker, name, value, contraticker, contraname, lastupdated) VALUES "
        "('2026-06-18', 'split', 'SPL', 'Spl', 2, '', '', '2026-12-19 00:00:00');\n"
    )
    assert _run(setup + listing.listing_sql("sep", 1, 0, ("2026-01-01", "2029-01-01"))) == [
        ["BAD", "2", "2026-06-16", "2026-06-17", "1.01", "1.01", "1", "1"],
    ]


def test_a_tickers_windows_become_one_row():
    assert listing.merged([
        ("BBB", 2, "2020-01-02", "2020-01-03", 1.01, 1.02, 0.5, 2),
        ("AAA", 1, "2021-01-04", "2021-01-04", 0.99, 0.99, 0.1, 0),
        ("BBB", 3, "2023-01-03", "2023-01-05", 1.0, 1.01, 0.7, 1),
    ]) == [
        ("AAA", 1, "2021-01-04", "2021-01-04", 0.99, 0.99, 0.1, 0),
        ("BBB", 5, "2020-01-02", "2023-01-05", 1.0, 1.02, 0.7, 3),
    ]


def test_a_refetched_row_replaces_a_scaled_one_only_when_its_stamp_is_not_older():
    setup = raw_table_ddl("sep") + raw_table_ddl("actions") + INSERT + ", ".join([
        _bar("OLD", "2026-06-17", 50.5, 50, "2026-12-18 06:12:05"),
        _bar("NEW", "2026-06-17", 50.5, 50, "2026-12-18 06:12:05"),
    ]) + ";\n" + INSERT + ", ".join([
        _bar("OLD", "2026-06-17", 50, 50, "2026-12-10 00:00:00"),
        _bar("NEW", "2026-06-17", 50, 50, "2026-12-19 00:00:00"),
    ]) + ";\n"
    assert _run(setup + listing.listing_sql("sep", 1, 0, ("2026-01-01", "2029-01-01"))) == [
        ["OLD", "1", "2026-06-17", "2026-06-17", "1.01", "1.01", "0.5", "1"],
    ]
