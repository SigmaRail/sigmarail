"""Fundamentals count from the session after they were filed (ADR 0105), on synthetic rows."""

from __future__ import annotations

import json
import re

import pytest

from tests.support.fundamentals_local import SCHEMA, SF1_DDL, fill, needs_local, rows, sf1_row

AS_REPORTED = {"arq": "10-schema-arq.sql", "ary": "11-schema-ary.sql", "art": "174-schema-art.sql"}


def _config(file_name: str) -> dict:
    text = (SCHEMA / file_name).read_text(encoding="utf-8")
    return json.loads(re.search(r"COMMENT '(\{.*\})'\nAS", text).group(1))


# --- rule 1: one row per filing ------------------------------------------------


@pytest.mark.parametrize("table", sorted(AS_REPORTED))
def test_an_as_reported_table_is_keyed_on_filing_date_and_period(table):
    text = (SCHEMA / AS_REPORTED[table]).read_text(encoding="utf-8")
    assert "ORDER BY (ticker, date, reportperiod)" in text
    config = _config(AS_REPORTED[table])
    # A filing never changes an earlier filing's row, so nothing later is read.
    assert config["lookahead_sessions"] == 0
    assert config["lookback"] == 0
    assert {"date", "reportperiod", "calendardate"} <= set(config["reads"]["sf1"])


@needs_local
@pytest.mark.parametrize("table,dimension", [("arq", "ARQ"), ("ary", "ARY"), ("art", "ART")])
def test_a_refiled_period_is_a_second_row_and_the_first_filing_keeps_its_values(table, dimension):
    setup = [
        SF1_DDL,
        sf1_row("AAA", dimension, "2024-05-02", "2024-03-30", "2024-03-31", revenue=100, epsdil=1.0),
        # The same period filed again four months later with other values.
        sf1_row("AAA", dimension, "2024-09-10", "2024-03-30", "2024-03-31", revenue=90, epsdil=0.8),
        fill(AS_REPORTED[table]),
    ]
    got = rows(setup, f"SELECT date, reportperiod, calendardate, revenue, epsdil FROM {table} FINAL ORDER BY date")
    assert got == [
        ("2024-05-02", "2024-03-30", "2024-03-31", "100", "1"),
        ("2024-09-10", "2024-03-30", "2024-03-31", "90", "0.8"),
    ]


@needs_local
@pytest.mark.parametrize("table,dimension", [("arq", "ARQ"), ("ary", "ARY"), ("art", "ART")])
def test_two_periods_filed_on_one_date_both_stay(table, dimension):
    setup = [
        SF1_DDL,
        sf1_row("AAA", dimension, "2024-08-01", "2024-03-30", "2024-03-31", revenue=100),
        sf1_row("AAA", dimension, "2024-08-01", "2024-06-29", "2024-06-30", revenue=110),
        fill(AS_REPORTED[table]),
    ]
    got = rows(setup, f"SELECT date, reportperiod, revenue FROM {table} FINAL ORDER BY reportperiod")
    assert got == [("2024-08-01", "2024-03-30", "100"), ("2024-08-01", "2024-06-29", "110")]


@needs_local
@pytest.mark.parametrize("table,dimension", [("arq", "ARQ"), ("ary", "ARY"), ("art", "ART")])
def test_a_filing_dated_before_its_period_end_is_not_loaded(table, dimension):
    setup = [
        SF1_DDL,
        sf1_row("AAA", dimension, "2024-03-15", "2024-03-30", "2024-03-31", revenue=100),
        # Filed on the period end itself: possible, and loaded.
        sf1_row("AAA", dimension, "2024-06-29", "2024-06-29", "2024-06-30", revenue=110),
        fill(AS_REPORTED[table]),
    ]
    assert rows(setup, f"SELECT date, revenue FROM {table} FINAL") == [("2024-06-29", "110")]


@needs_local
def test_a_chunk_loads_the_filings_dated_in_it_whatever_their_period():
    setup = [
        SF1_DDL,
        sf1_row("AAA", "ARQ", "2024-05-02", "2024-03-30", "2024-03-31", revenue=100),
        # A period that ended years before the chunk, filed in it.
        sf1_row("AAA", "ARQ", "2024-07-15", "2021-03-27", "2021-03-31", revenue=70),
        sf1_row("AAA", "ARQ", "2024-11-01", "2024-09-28", "2024-09-30", revenue=120),
        # Another dimension's row on the same key is another table's.
        sf1_row("AAA", "MRQ", "2024-06-30", "2024-06-30", "2024-06-30", revenue=999),
        fill(AS_REPORTED["arq"], start="2024-07-01", end="2024-12-31"),
    ]
    got = rows(setup, "SELECT date, reportperiod, revenue FROM arq FINAL ORDER BY date")
    assert got == [("2024-07-15", "2021-03-27", "70"), ("2024-11-01", "2024-09-28", "120")]


@needs_local
def test_art_keeps_capex_abs():
    setup = [
        SF1_DDL,
        sf1_row("AAA", "ART", "2024-05-02", "2024-03-30", "2024-03-31", capex=-25),
        fill(AS_REPORTED["art"]),
    ]
    assert rows(setup, "SELECT capex, capex_abs FROM art FINAL") == [("-25", "25")]


# --- the populate dates an as-reported target by filing date -------------------


def _populator(result_rows):
    from unittest.mock import MagicMock

    from sigmarail.populate import DataPopulator

    populator = DataPopulator.__new__(DataPopulator)
    populator.client = MagicMock()
    populator.client.query.return_value.result_rows = result_rows
    return populator


def test_freshness_compares_an_as_reported_target_by_filing_date_without_the_rows_left_out():
    populator = _populator([["2024-05-02"]])
    assert populator._get_freshness_start_date_for_source("sf1", "arq", "ARQ") == "2024-05-02"
    query = populator.client.query.call_args.args[0]
    assert "SELECT date as date" in query and "dimension = 'ARQ'" in query
    # A row the transform never loads must not read as missing from the target on every run.
    assert "date >= reportperiod" in query


def test_freshness_still_compares_a_restated_target_by_calendardate():
    populator = _populator([["2024-03-31"]])
    populator._get_freshness_start_date_for_source("sf1", "mrq", "MRQ")
    query = populator.client.query.call_args.args[0]
    assert "SELECT calendardate as date" in query and "reportperiod" not in query


def test_the_populate_log_counts_the_filings_dated_before_their_period_end(caplog):
    from types import SimpleNamespace

    populator = _populator([[3]])
    spec = SimpleNamespace(config={"sf1_dimension": "ARQ"}, name="arq", path=None, view_name="xform_arq")
    with caplog.at_level("WARNING"):
        populator._log_filed_before_period(spec, "2024-01-01", "2024-06-30")
    assert "date < reportperiod" in populator.client.query.call_args.args[0]
    assert "3 SF1 ARQ row(s) filed before their period end" in caplog.text

    restated = _populator([[3]])
    restated._log_filed_before_period(SimpleNamespace(config={"sf1_dimension": "MRQ"}), "2024-01-01", "2024-06-30")
    restated.client.query.assert_not_called()
