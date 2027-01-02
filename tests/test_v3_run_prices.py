"""The bars, dividends and splits of a backtest's files are LEAN's (ADR 0159).

Real ClickHouse (``clickhouse local``) on the stored tables' columns. Each expected number is worked
out by hand from the rows, as the engine's provider scales, rounds and restates them.
"""

from __future__ import annotations

import shutil

import pytest

from sigmarail.v3_run_prices import next_session_splits, run_action_rows, run_bar_rows
from tests.test_condition_counts import LocalClient

pytestmark = pytest.mark.skipif(shutil.which("clickhouse") is None, reason="clickhouse binary not installed")

TABLES = """
CREATE TABLE daily_prices (ticker String, date Date, open Nullable(Float64), high Nullable(Float64), low Nullable(Float64),
  close Nullable(Float64), volume Nullable(Float64), closeunadj Nullable(Float64), lastupdated DateTime)
  ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);
CREATE TABLE actions (date Date, action LowCardinality(String), ticker String, value Nullable(Float64),
  contraticker String, lastupdated DateTime)
  ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date, action, contraticker);
"""
OLD, NEW = "2032-03-04 18:00:00", "2032-03-04 19:00:00"
#: SPL's later 2:1 splits leave a quarter of its price and four times its volume; THR's ratio is 10/3.
PRICES = f"""
INSERT INTO daily_prices VALUES
('SPL', '2032-03-02', 1, 1, 1, 1, 1, 1, '{OLD}'),
('SPL', '2032-03-02', 24.5, 26, 24, 25, 4000, 100, '{NEW}'),
('SPL', '2032-03-03', 51, 52, 50, 51, 2000, 102, '{OLD}'),
('THR', '2032-03-02', 2, 4, 1, 3, 1001, 10, '{OLD}'),
('UNK', '2032-03-02', NULL, NULL, NULL, 3, 1000, 10.00006, '{OLD}'),
('NOV', '2032-03-02', 5, 5, 5, 5, NULL, 5, '{OLD}'),
('ZCL', '2032-03-02', 5, 5, 5, 0, 500, 5, '{OLD}'),
('ZUN', '2032-03-02', 5, 5, 5, 5, 500, 0, '{OLD}');
"""


def _bar(open_, high, low, close, volume) -> dict:
    return {"open": open_, "high": high, "low": low, "closeunadj": close, "volume": volume}


def test_bars_are_scaled_and_rounded_as_lean_reads_them():
    client = LocalClient(TABLES + PRICES)
    bars = run_bar_rows({"2032-03-02": ["NOV", "SPL", "THR", "UNK", "ZCL", "ZUN"], "2032-03-03": ["SPL", "THR"]},
                        client=client)
    assert bars == {
        "2032-03-02": {
            "NOV": None, "ZCL": None, "ZUN": None,
            "SPL": _bar(98.0, 104.0, 96.0, 100.0, 1000.0),
            # 2, 4 and 1 times 10/3, to four decimals; 1001 shares over 10/3 is 300.3.
            "THR": _bar(6.6667, 13.3333, 3.3333, 10.0, 300.0),
            # An unknown open, high or low is the close, which LEAN stores to four decimals.
            "UNK": _bar(10.0001, 10.0001, 10.0001, 10.0001, 300.0)},
        "2032-03-03": {"SPL": _bar(102.0, 104.0, 100.0, 102.0, 1000.0), "THR": None}}
    assert len(client.statements) == 1


#: Monday 1 March to Tuesday 9 March.
SESSIONS = ["2032-03-01", "2032-03-02", "2032-03-03", "2032-03-04", "2032-03-05", "2032-03-08", "2032-03-09"]
ACTIONS = f"""
INSERT INTO actions VALUES
('2032-03-04', 'dividend', 'WKD', 7, '', '{OLD}'),
('2032-03-05', 'dividend', 'WKD', 0.5, '', '{OLD}'),
('2032-03-06', 'dividend', 'WKD', 0.25, '', '{OLD}'),
('2032-03-06', 'dividend', 'WKD', 0.25, 'N/A', '{OLD}'),
('2032-03-07', 'split', 'WKD', 2, '', '{OLD}'),
('2032-03-09', 'dividend', 'WKD', 0.1, '', '{OLD}'),
('2032-03-09', 'split', 'WKD', 3, '', '{OLD}'),
('2032-03-08', 'dividend', 'ZRO', 0, '', '{OLD}'),
('2032-03-08', 'dividend', 'UNK', NULL, '', '{OLD}'),
('2032-03-08', 'listed', 'UNK', 1, '', '{OLD}');
"""


def test_actions_take_effect_at_the_next_session_and_dividends_are_as_paid():
    client = LocalClient(TABLES + ACTIONS)
    listed = {day: ["UNK", "WKD", "ZRO"] for day in SESSIONS[4:]}
    assert run_action_rows(listed, SESSIONS, client=client) == {
        # 0.5 a share after the 2:1 and 3:1 splits was 3.0 a share on Friday; Thursday's is no date read.
        "2032-03-05": {"WKD": [{"action": "dividend", "value": 3.0}]},
        # Saturday's dividend (once, though stored twice) was before Sunday's split: 0.25 x 2 x 3.
        "2032-03-08": {"WKD": [{"action": "dividend", "value": 1.5}, {"action": "split", "value": 2.0}]},
        # The split of its own date is no later split.
        "2032-03-09": {"WKD": [{"action": "dividend", "value": 0.1}, {"action": "split", "value": 3.0}]}}
    assert len(client.statements) == 1


def test_an_action_is_only_in_the_file_of_a_date_that_lists_its_stock():
    client = LocalClient(TABLES + ACTIONS)
    assert run_action_rows({"2032-03-08": ["ZRO"], "2032-03-09": ["WKD"]}, SESSIONS, client=client) == {
        "2032-03-08": {}, "2032-03-09": {"WKD": [{"action": "dividend", "value": 0.1}, {"action": "split", "value": 3.0}]}}


def test_a_split_is_in_the_file_of_the_session_before_it():
    client = LocalClient(TABLES + ACTIONS)
    listed = {"2032-03-04": ["WKD"], "2032-03-05": ["UNK", "WKD"], "2032-03-08": ["WKD", "ZRO"], "2032-03-09": ["WKD"]}
    assert next_session_splits(listed, SESSIONS, client=client) == {
        # Sunday's 2:1 takes effect on Monday, so Friday's file has it; Tuesday's 3:1 is in Monday's.
        "2032-03-04": {}, "2032-03-05": {"WKD": 2.0}, "2032-03-08": {"WKD": 3.0},
        # The last session has no next one.
        "2032-03-09": {}}
    assert next_session_splits({"2032-03-08": ["ZRO"]}, SESSIONS, client=client) == {"2032-03-08": {}}


def test_no_stock_listed_reads_nothing():
    client = LocalClient(TABLES)
    assert run_bar_rows({"2032-03-02": []}, client=client) == {"2032-03-02": {}}
    assert run_action_rows({"2032-03-02": []}, SESSIONS, client=client) == {"2032-03-02": {}}
    assert client.statements == []
