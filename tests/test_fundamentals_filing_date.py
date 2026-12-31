"""Fundamentals count from the session after they were filed (ADR 0105), on synthetic rows."""

from __future__ import annotations

import json
import re

import pytest

from tests.support.fundamentals_local import SCHEMA, SF1_DDL, fill, needs_local, rows, sf1_row
from tests.support.old_key import keyed_text
from tests.support.ticker_gate import gate_sql

AS_REPORTED = {"arq": "10-schema-arq.sql", "ary": "11-schema-ary.sql", "art": "174-schema-art.sql"}
GATE_SOURCES = ["tickers", "security_type_map", "actions"]  # the ticker gate's own sources (ADR 0135)


def _config(file_name: str, text: str | None = None) -> dict:
    text = text or (SCHEMA / file_name).read_text(encoding="utf-8")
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


# --- rules 2 and 3: the derived tables hold what was known ----------------------

ARQ_DERIVED = "167-schema-arq_derived.sql"

#: Eight quarters of AAA, each filed about a month after it ended: (filed, reportperiod, revenue, epsdil).
AAA_QUARTERS = [
    ("2023-02-01", "2022-12-31", 100, 1.00),
    ("2023-05-01", "2023-03-31", 110, 1.10),
    ("2023-08-01", "2023-06-30", 120, 1.20),
    ("2023-11-01", "2023-09-30", 130, 1.30),
    ("2024-02-01", "2023-12-31", 150, 1.50),
    ("2024-05-01", "2024-03-31", 176, 1.76),
    ("2024-08-01", "2024-06-30", 204, 2.04),
    ("2024-11-01", "2024-09-30", 234, 2.34),
]


def _arq(quarters=AAA_QUARTERS, ticker="AAA", skip=()):
    return [
        sf1_row(ticker, "ARQ", filed, period, period, revenue=revenue, epsdil=eps, netinccmn=revenue / 10)
        for filed, period, revenue, eps in quarters
        if period not in skip
    ]


def _arq_derived(extra=(), columns="date, datekey, reportperiod, filings, round(revenue_growth_yoy, 4)", **arq):
    setup = [SF1_DDL, *_arq(**arq), *extra, fill(AS_REPORTED["arq"]), fill(ARQ_DERIVED)]
    return rows(setup, f"SELECT {columns} FROM arq_derived FINAL ORDER BY ticker, date")


@needs_local
def test_a_derived_row_per_filing_date_names_the_filing_in_use_and_compares_by_calendar_quarter():
    got = _arq_derived()
    assert [r[0] for r in got] == [q[0] for q in AAA_QUARTERS]
    # The first four quarters have no quarter a year earlier: unknown, not zero.
    assert [r[4] for r in got[:4]] == ["\\N"] * 4
    assert got[4:] == [
        ("2024-02-01", "2024-02-01", "2023-12-31", "1", "0.5"),
        ("2024-05-01", "2024-05-01", "2024-03-31", "1", "0.6"),
        ("2024-08-01", "2024-08-01", "2024-06-30", "1", "0.7"),
        ("2024-11-01", "2024-11-01", "2024-09-30", "1", "0.8"),
    ]


@needs_local
def test_a_refiled_current_period_replaces_its_values_and_counts_two_filings():
    refiling = sf1_row("AAA", "ARQ", "2024-11-20", "2024-09-30", "2024-09-30", revenue=260, epsdil=2.6, netinccmn=26)
    got = _arq_derived(extra=[refiling])
    assert got[-2:] == [
        ("2024-11-01", "2024-11-01", "2024-09-30", "1", "0.8"),
        # From the refiling's date the current period reads the refiled values: 260 / 130 - 1.
        ("2024-11-20", "2024-11-20", "2024-09-30", "2", "1"),
    ]


@needs_local
def test_a_refiled_older_period_changes_the_comparison_and_never_becomes_the_current_period():
    # The quarter a year before the current one is filed again after the current quarter.
    refiling = sf1_row("AAA", "ARQ", "2024-12-10", "2023-09-30", "2023-09-30", revenue=117, epsdil=1.17, netinccmn=11.7)
    got = _arq_derived(extra=[refiling])
    assert got[-2:] == [
        ("2024-11-01", "2024-11-01", "2024-09-30", "1", "0.8"),
        # Still the 2024-09-30 period and its one filing; the comparison is now 234 / 117 - 1.
        ("2024-12-10", "2024-11-01", "2024-09-30", "1", "1"),
    ]
    # The rows before the refiling keep what was known then.
    assert got[3] == ("2023-11-01", "2023-11-01", "2023-09-30", "1", "\\N")


@needs_local
def test_a_missing_comparison_quarter_is_unknown_and_never_the_quarter_before_it():
    got = _arq_derived(skip={"2023-09-30"}, columns="date, round(revenue_growth_yoy, 4), round(revenue_growth_qoq, 4)")
    by_date = {r[0]: r[1:] for r in got}
    # 2024-09-30 has no known quarter a year earlier. A lag over rows would pair it with 2023-06-30.
    assert by_date["2024-11-01"] == ("\\N", "0.1471")
    # 2023-12-31 has no known quarter before it for the quarter-over-quarter figure.
    assert by_date["2024-02-01"] == ("0.5", "\\N")
    assert by_date["2024-08-01"] == ("0.7", "0.1591")


@needs_local
def test_acceleration_steps_one_value_per_quarter_never_across_two_filings_of_one_quarter():
    # Year-over-year revenue growth runs 0.5, 0.6, 0.7, 0.8: rising for three quarters.
    columns = "date, revenue_acceleration_q2, revenue_acceleration_q3, eps_acceleration_qoq, pmi_up_q2"
    got = {r[0]: r[1:] for r in _arq_derived(columns=columns)}
    assert got["2024-05-01"][:2] == ("\\N", "\\N")
    assert got["2024-08-01"][:2] == ("1", "\\N")
    assert got["2024-11-01"][:2] == ("1", "1")
    # Net margin is a constant 10%: not rising, and known.
    assert got["2024-11-01"][3] == "0"
    # A second filing of the current quarter with lower revenue: growth 234 -> 190 gives 0.4615.
    # The step back is still the quarter before (0.7), not the first filing of this quarter (0.8).
    refiling = sf1_row("AAA", "ARQ", "2024-11-20", "2024-09-30", "2024-09-30", revenue=190, epsdil=2.34, netinccmn=19)
    again = {r[0]: r[1:] for r in _arq_derived(extra=[refiling], columns=columns)}
    assert again["2024-11-20"][:2] == ("0", "0")
    assert again["2024-11-01"][:2] == ("1", "1")


@needs_local
def test_two_periods_filed_on_one_date_give_one_derived_row_for_the_later_period():
    both = [
        ("2024-08-01", "2024-03-31", 176, 1.76),
        ("2024-08-01", "2024-06-30", 204, 2.04),
    ]
    got = _arq_derived(quarters=both, columns="date, datekey, reportperiod, filings, round(revenue_growth_qoq, 4)")
    assert got == [("2024-08-01", "2024-08-01", "2024-06-30", "1", "0.1591")]


@needs_local
def test_a_chunk_writes_its_own_filing_dates_from_every_earlier_filing():
    setup = [SF1_DDL, *_arq(), fill(AS_REPORTED["arq"]), fill(ARQ_DERIVED, start="2024-07-01", end="2024-12-31")]
    got = rows(setup, "SELECT date, round(revenue_growth_yoy, 4) FROM arq_derived FINAL ORDER BY date")
    assert got == [("2024-08-01", "0.7"), ("2024-11-01", "0.8")]


ARY_DERIVED = "168-schema-ary_derived.sql"

#: Five fiscal years of AAA, each filed in February: (filed, reportperiod, revenue, epsdil).
AAA_YEARS = [
    ("2020-02-15", "2019-12-31", 100, 1.0),
    ("2021-02-15", "2020-12-31", 110, 1.1),
    ("2022-02-15", "2021-12-31", 132, 1.32),
    ("2023-02-15", "2022-12-31", 171.6, 1.716),
    ("2024-02-15", "2023-12-31", 240.24, 2.4024),
]


def _ary_derived(extra=(), skip=(), columns="date, datekey, reportperiod, filings, round(revenue_yoy_growth, 4)"):
    setup = [
        SF1_DDL,
        *(sf1_row("AAA", "ARY", f, p, p, revenue=r, epsdil=e) for f, p, r, e in AAA_YEARS if p not in skip),
        *extra,
        fill(AS_REPORTED["ary"]),
        fill(ARY_DERIVED),
    ]
    return rows(setup, f"SELECT {columns} FROM ary_derived FINAL ORDER BY date")


def test_ary_derived_reads_only_its_own_dimension():
    config = _config(ARY_DERIVED)
    # Its own dimension, and the ticker gate it joins (ADR 0135).
    assert config["sources"] == ["ary", *GATE_SOURCES] and set(config["reads"]) == {"ary", *GATE_SOURCES}
    assert config["lookahead_sessions"] == 0
    text = (SCHEMA / ARY_DERIVED).read_text(encoding="utf-8")
    assert "_rank" not in text, "the ranks are in ary_derived_restated (ADR 0105 rule 5)"


@needs_local
def test_ary_derived_compares_each_year_with_the_calendar_year_before_and_three_before():
    columns = "date, round(revenue_yoy_growth, 4), round(eps_growth_3y_cagr, 4), revenue_acceleration_fy"
    got = _ary_derived(columns=columns)
    assert got == [
        ("2020-02-15", "\\N", "\\N", "\\N"),
        ("2021-02-15", "0.1", "\\N", "\\N"),
        ("2022-02-15", "0.2", "\\N", "1"),
        ("2023-02-15", "0.3", "0.1972", "1"),
        ("2024-02-15", "0.4", "0.2974", "1"),
    ]


@needs_local
def test_ary_derived_a_missing_year_is_unknown_and_a_refiled_year_replaces_its_values():
    got = {r[0]: r[1:] for r in _ary_derived(skip={"2021-12-31"}, columns="date, round(revenue_yoy_growth, 4), revenue_acceleration_fy")}
    # 2022 has no known 2021 to compare with; a lag over rows would compare it with 2020.
    assert got["2023-02-15"] == ("\\N", "\\N")
    assert got["2024-02-15"] == ("0.4", "\\N")
    refiling = sf1_row("AAA", "ARY", "2024-06-01", "2023-12-31", "2023-12-31", revenue=257.4, epsdil=2.574)
    again = _ary_derived(extra=[refiling])
    assert again[-1] == ("2024-06-01", "2024-06-01", "2023-12-31", "2", "0.5")


ART_DERIVED = "175-schema-art_derived.sql"


def _art_quarters(n, start_year=2019, skip=()):
    """n consecutive calendar quarters of trailing figures, each filed 40 days after it ended."""
    from datetime import date, timedelta

    out = []
    for i in range(n):
        year, quarter = start_year + i // 4, i % 4 + 1
        end = date(year + (quarter == 4), 1 if quarter == 4 else quarter * 3 + 1, 1) - timedelta(days=1)
        if end.isoformat() in skip:
            continue
        capex = -(10 + i)  # capex_abs 10, 11, 12, ...
        out.append(sf1_row(
            "AAA", "ART", (end + timedelta(days=40)).isoformat(), end.isoformat(), end.isoformat(),
            revenue=1000, ncfo=100, fcf=100 + capex, capex=capex, depamor=-20,
        ))
    return out


def _art_derived(quarters, columns):
    setup = [SF1_DDL, *quarters, fill(AS_REPORTED["art"]), fill(ART_DERIVED)]
    return rows(setup, f"SELECT {columns} FROM art_derived FINAL ORDER BY date")


def test_art_derived_reads_only_its_own_dimension():
    config = _config(ART_DERIVED)
    # Its own dimension, and the ticker gate it joins (ADR 0135).
    assert config["sources"] == ["art", *GATE_SOURCES] and set(config["reads"]) == {"art", *GATE_SOURCES}
    text = (SCHEMA / ART_DERIVED).read_text(encoding="utf-8")
    view = text[text.index("CREATE VIEW"):]
    assert "_rank" not in view and "cash_posture_disagree" not in view and "mrt_derived" not in view


@needs_local
def test_art_derived_ratios_and_capex_history_step_by_calendar_quarter():
    got = _art_derived(
        _art_quarters(21),
        "calendardate, round(capex_to_ocf, 4), round(capex_to_da, 4), fcf_recon_gap, "
        "round(capex_yoy_growth, 4), round(capex_vs_5y, 4), cash_posture",
    )
    assert len(got) == 21
    assert got[0] == ("2019-03-31", "0.1", "0.5", "0", "\\N", "\\N", "0")
    assert got[4][4] == "0.4", "capex 14 against 10 four quarters earlier"
    # Twenty known quarters first on the 20th: 29 / avg(10..29) = 29 / 19.5.
    assert got[18][5] == "\\N" and got[19][5] == "1.4872"
    assert got[20][1] == "0.3" and got[20][6] == "1"


@needs_local
def test_art_derived_a_missing_quarter_leaves_its_comparisons_unknown():
    got = {r[0]: r[1:] for r in _art_derived(
        _art_quarters(26, skip={"2020-06-30"}), "calendardate, round(capex_yoy_growth, 4), round(capex_vs_5y, 4)"
    )}
    assert got["2021-06-30"][0] == "\\N", "no known quarter four earlier"
    assert got["2021-03-31"][0] == "0.2857", "capex 18 against 14"
    # The 20-quarter average needs every quarter: unknown while the gap is inside the window.
    assert got["2025-03-31"][1] == "\\N" and got["2025-06-30"][1] != "\\N"


# --- rule 5: the restated ranks keep today's calendar-period values --------------

TICKERS_DDL = (
    "CREATE TABLE tickers (`table` String, ticker String, permaticker String DEFAULT concat('id-', ticker), "
    "name String DEFAULT ticker, sector String, industry String, "
    "category String DEFAULT '', siccode String DEFAULT '', lastupdated DateTime DEFAULT now()) "
    "ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (`table`, ticker);\n" + gate_sql(admit_all=True) +
    "INSERT INTO tickers (`table`, ticker, sector, industry) VALUES "
    "('SEP', 'AAA', 'Tech', 'Software'), ('SEP', 'BBB', 'Tech', 'Software'), ('SEP', 'CCC', 'Tech', 'Software');\n"
)


@needs_local
def test_ary_derived_restated_ranks_each_calendar_year_from_each_tickers_latest_filing():
    setup = [
        SF1_DDL, TICKERS_DDL,
        sf1_row("AAA", "ARY", "2023-02-10", "2022-12-31", "2022-12-31", revenue=100, netmargin=0.10),
        sf1_row("AAA", "ARY", "2024-02-10", "2023-12-31", "2023-12-31", revenue=110, netmargin=0.10),
        sf1_row("BBB", "ARY", "2023-03-10", "2022-12-31", "2022-12-31", revenue=100, netmargin=0.20),
        sf1_row("BBB", "ARY", "2024-03-10", "2023-12-31", "2023-12-31", revenue=150, netmargin=0.05),
        # BBB refiles 2023 later with a margin above AAA's: the restated rank takes it.
        sf1_row("BBB", "ARY", "2024-09-10", "2023-12-31", "2023-12-31", revenue=150, netmargin=0.30),
        fill(AS_REPORTED["ary"]),
        fill("172-schema-ary_derived_restated.sql"),
    ]
    got = rows(setup, "SELECT ticker, date, revenue_yoy_growth_industry_rank, netmargin_industry_rank "
                      "FROM ary_derived_restated FINAL ORDER BY date, ticker")
    assert got == [
        ("AAA", "2022-12-31", "0", "0"),
        ("BBB", "2022-12-31", "0", "100"),
        ("AAA", "2023-12-31", "0", "0"),
        ("BBB", "2023-12-31", "100", "100"),
    ]


@needs_local
def test_art_derived_restated_ranks_a_quarter_and_compares_cash_posture_with_mrt():
    setup = [
        SF1_DDL, TICKERS_DDL,
        "CREATE TABLE mrt_derived (ticker String, date Date, cash_posture Nullable(Int8)) ENGINE = ReplacingMergeTree ORDER BY (ticker, date);\n"
        "INSERT INTO mrt_derived VALUES ('AAA', '2024-03-31', 1), ('BBB', '2024-03-31', 0);\n",
        sf1_row("AAA", "ART", "2024-05-01", "2024-03-30", "2024-03-31", ncfo=100, capex=-30),
        sf1_row("BBB", "ART", "2024-05-02", "2024-03-30", "2024-03-31", ncfo=100, capex=-60),
        sf1_row("CCC", "ART", "2024-05-03", "2024-03-30", "2024-03-31", ncfo=-5, capex=-10),
        fill(AS_REPORTED["art"]),
        fill("173-schema-art_derived_restated.sql"),
    ]
    got = rows(setup, "SELECT ticker, date, capex_to_ocf_industry_rank, cash_posture_disagree "
                      "FROM art_derived_restated FINAL ORDER BY ticker")
    # CCC's negative cash flow ranks lowest; its posture is unknown and has no MRT row.
    assert got == [
        ("AAA", "2024-03-31", "50", "0"),
        ("BBB", "2024-03-31", "100", "1"),
        ("CCC", "2024-03-31", "0", "\\N"),
    ]



@needs_local
def test_restated_values_all_come_from_the_latest_filing_even_when_it_leaves_one_unknown():
    # AAA refiles its quarter with no capex: the restated value is unknown, never the older
    # filing's capex beside the newer filing's cash flow (ADR 0105 rule 5).
    setup = [
        SF1_DDL, TICKERS_DDL,
        "CREATE TABLE mrt_derived (ticker String, date Date, cash_posture Nullable(Int8)) ENGINE = ReplacingMergeTree ORDER BY (ticker, date);\n"
        "INSERT INTO mrt_derived VALUES ('AAA', '2024-03-31', 1), ('BBB', '2024-03-31', 0);\n",
        sf1_row("AAA", "ART", "2024-05-01", "2024-03-30", "2024-03-31", ncfo=100, capex=-30),
        sf1_row("BBB", "ART", "2024-05-02", "2024-03-30", "2024-03-31", ncfo=100, capex=-60),
        fill(AS_REPORTED["art"]),
        # The test SF1 has no NULLs, so the refiling goes straight into the as-reported table.
        "INSERT INTO art (ticker, date, reportperiod, calendardate, ncfo, capex_abs) "
        "VALUES ('AAA', '2024-08-01', '2024-03-30', '2024-03-31', 200, NULL);\n",
        fill("173-schema-art_derived_restated.sql"),
    ]
    got = rows(setup, "SELECT ticker, cash_posture_disagree FROM art_derived_restated FINAL ORDER BY ticker")
    # Taking capex from the first filing would give AAA a posture of 0 (30 / 200) and a disagreement.
    assert got == [("AAA", "\\N"), ("BBB", "1")]


# --- the restated ranks leave out a period dated inside a shell window (ADR 0135 rules 1 and 8) ---

#: MRG is listed on 2021-03-01 and merges on 2022-09-15: its shell window is those days, the
#: merger date left out. AAA and CCC have no window.
SHELL_TICKERS_DDL = (
    TICKERS_DDL.replace("('SEP', 'BBB', 'Tech', 'Software')", "('SEP', 'MRG', 'Tech', 'Software')")
    + "INSERT INTO actions (date, action, ticker, contraticker) VALUES "
    "('2021-03-01', 'listed', 'MRG', ''), ('2022-09-15', 'spacmerger', 'MRG', '');\n"
)


@needs_local
def test_ary_derived_restated_leaves_out_a_year_dated_in_the_shell_window_and_growth_against_it_is_unknown():
    setup = [
        SF1_DDL, SHELL_TICKERS_DDL,
        sf1_row("AAA", "ARY", "2022-02-10", "2021-12-31", "2021-12-31", revenue=100),
        sf1_row("AAA", "ARY", "2023-02-10", "2022-12-31", "2022-12-31", revenue=200),
        sf1_row("AAA", "ARY", "2024-02-10", "2023-12-31", "2023-12-31", revenue=300),
        # MRG's shell year 2021, filed after the merger: the as-reported table keeps the filing
        # (its date is outside the window), the restated view dates the row 2021-12-31.
        sf1_row("MRG", "ARY", "2022-11-01", "2021-12-31", "2021-12-31", revenue=100),
        sf1_row("MRG", "ARY", "2023-02-10", "2022-12-31", "2022-12-31", revenue=150),
        sf1_row("MRG", "ARY", "2024-02-10", "2023-12-31", "2023-12-31", revenue=180),
        # CCC's first year is 2022: its 2022 growth is unknown, as any first year's is.
        sf1_row("CCC", "ARY", "2023-02-10", "2022-12-31", "2022-12-31", revenue=100),
        sf1_row("CCC", "ARY", "2024-02-10", "2023-12-31", "2023-12-31", revenue=200),
        fill(AS_REPORTED["ary"]),
        fill("172-schema-ary_derived_restated.sql"),
    ]
    assert rows(setup, "SELECT date, revenue FROM ary FINAL WHERE ticker = 'MRG' ORDER BY date") == [
        ("2022-11-01", "100"), ("2023-02-10", "150"), ("2024-02-10", "180"),
    ]
    got = rows(setup, "SELECT ticker, date, revenue_yoy_growth_industry_rank "
                      "FROM ary_derived_restated FINAL ORDER BY date, ticker")
    # 2022: AAA grew 100 -> 200 (1.0). MRG's growth is unknown, so it ranks with CCC, whose is
    # too, after AAA: 1 of 2 places up, 50. Measured against the shell year it would be
    # 100 -> 150 (0.5), the lowest: MRG 0, AAA 50, CCC 100.
    # 2023: MRG 150 -> 180 (0.2), AAA 200 -> 300 (0.5), CCC 100 -> 200 (1.0).
    assert got == [
        ("AAA", "2021-12-31", "0"),
        ("AAA", "2022-12-31", "0"),
        ("CCC", "2022-12-31", "50"),
        ("MRG", "2022-12-31", "50"),
        ("AAA", "2023-12-31", "50"),
        ("CCC", "2023-12-31", "100"),
        ("MRG", "2023-12-31", "0"),
    ]


@needs_local
def test_art_derived_restated_leaves_out_a_quarter_dated_in_the_shell_window():
    setup = [
        SF1_DDL, SHELL_TICKERS_DDL,
        "CREATE TABLE mrt_derived (ticker String, date Date, cash_posture Nullable(Int8)) ENGINE = ReplacingMergeTree ORDER BY (ticker, date);\n"
        "INSERT INTO mrt_derived VALUES ('AAA', '2022-06-30', 1), ('AAA', '2022-12-31', 1), ('MRG', '2022-12-31', 1);\n",
        sf1_row("AAA", "ART", "2022-08-01", "2022-06-30", "2022-06-30", ncfo=100, capex=-30),
        sf1_row("AAA", "ART", "2023-02-10", "2022-12-31", "2022-12-31", ncfo=100, capex=-30),
        # MRG's shell quarter, filed after the merger; then its first quarter after it.
        sf1_row("MRG", "ART", "2022-11-01", "2022-06-30", "2022-06-30", ncfo=100, capex=-60),
        sf1_row("MRG", "ART", "2023-02-10", "2022-12-31", "2022-12-31", ncfo=100, capex=-60),
        fill(AS_REPORTED["art"]),
        fill("173-schema-art_derived_restated.sql"),
    ]
    assert rows(setup, "SELECT date FROM art FINAL WHERE ticker = 'MRG' ORDER BY date") == [
        ("2022-11-01",), ("2023-02-10",),
    ]
    got = rows(setup, "SELECT ticker, date, capex_to_ocf_industry_rank, cash_posture_disagree "
                      "FROM art_derived_restated FINAL ORDER BY date, ticker")
    # AAA spends 0.3 of its cash flow (posture 1, as MRT says), MRG 0.6 (posture 2, MRT says 1).
    assert got == [
        ("AAA", "2022-06-30", "0", "0"),
        ("AAA", "2022-12-31", "0", "0"),
        ("MRG", "2022-12-31", "100", "1"),
    ]


# --- rules 2 and 4: daily_fundamentals reads what a session knows ----------------

DAILY = "15-schema-daily_fundamentals.sql"
DAILY_METRICS_DDL = (
    "CREATE TABLE daily_metrics (ticker String, date Date, lastupdated DateTime DEFAULT now()) "
    "ENGINE = ReplacingMergeTree(lastupdated) ORDER BY (ticker, date);\n"
)


def _sessions(ticker, days):
    return f"INSERT INTO daily_metrics (ticker, date) VALUES {', '.join(f'({chr(39)}{ticker}{chr(39)}, {chr(39)}{d}{chr(39)})' for d in days)};\n"


def _daily(filings, sessions, columns):
    setup = [
        SF1_DDL, DAILY_METRICS_DDL, _sessions("AAPL", sessions), *filings,
        fill(AS_REPORTED["arq"]), fill(AS_REPORTED["ary"]), fill(AS_REPORTED["art"]),
        fill(ARQ_DERIVED), fill(ARY_DERIVED), fill(ART_DERIVED),
        fill(DAILY),
    ]
    return {r[0]: r[1:] for r in rows(setup, f"SELECT date, {columns} FROM daily_fundamentals FINAL ORDER BY date")}


def test_daily_fundamentals_reads_only_point_in_time_sources():
    config = _config(DAILY)
    assert config["sources"] == ["daily_metrics", "arq", "arq_derived", "ary", "ary_derived", "art", "art_derived"]
    assert config["lookahead_sessions"] == 0
    text = (SCHEMA / DAILY).read_text(encoding="utf-8")
    for gone in ("mrt_", "mrq_", "mry_", "company_name", "_industry_rank", "_sector_rank", "cash_posture_disagree"):
        assert gone not in text, gone
    for fact in ("arq_datekey", "arq_filings", "ary_datekey", "ary_filings", "art_datekey", "art_filings",
                 "art_roe", "art_currentratio", "art_grossmargin", "art_netmargin"):
        assert f"`{fact}`" in text, fact


@needs_local
def test_a_quarter_filed_on_a_friday_first_counts_on_the_next_session():
    # AAPL's FY24 Q4 (period end 2024-09-28) was filed on Friday 2024-11-01 (#983).
    filings = [
        sf1_row("AAPL", "ARQ", "2024-08-02", "2024-06-29", "2024-06-30", revenue=85.8, epsdil=1.40),
        sf1_row("AAPL", "ARQ", "2024-11-01", "2024-09-28", "2024-09-30", revenue=94.9, epsdil=0.97),
    ]
    got = _daily(filings, ["2024-08-01", "2024-08-02", "2024-08-05", "2024-10-31", "2024-11-01", "2024-11-04"],
                 "arq_revenue, arq_datekey, arq_filings, ary_revenue, ary_datekey")
    # No filing known before the first one: every ARQ field is unknown, and so is every ARY field.
    assert got["2024-08-01"] == ("\\N", "\\N", "\\N", "\\N", "\\N")
    assert got["2024-08-02"] == ("\\N", "\\N", "\\N", "\\N", "\\N"), "not on its own filing date"
    assert got["2024-08-05"] == ("85.8", "2024-08-02", "1", "\\N", "\\N")
    assert got["2024-11-01"] == ("85.8", "2024-08-02", "1", "\\N", "\\N")
    assert got["2024-11-04"] == ("94.9", "2024-11-01", "1", "\\N", "\\N")


@needs_local
def test_a_refiling_of_the_current_quarter_switches_datekey_and_filings_on_the_session_after():
    # LCNB's 2026-09-30 quarter, filed 2026-11-04 and again 2026-11-19 (ADR 0105, done when).
    filings = [
        sf1_row("AAPL", "ARQ", "2026-11-04", "2026-09-30", "2026-09-30", revenue=50),
        sf1_row("AAPL", "ARQ", "2026-11-19", "2026-09-30", "2026-09-30", revenue=52),
    ]
    got = _daily(filings, ["2026-11-04", "2026-11-05", "2026-11-19", "2026-11-20"], "arq_revenue, arq_datekey, arq_filings")
    assert got["2026-11-04"] == ("\\N", "\\N", "\\N")
    assert got["2026-11-05"] == ("50", "2026-11-04", "1")
    assert got["2026-11-19"] == ("50", "2026-11-04", "1")
    assert got["2026-11-20"] == ("52", "2026-11-19", "2")


@needs_local
def test_the_art_ratings_inputs_come_from_the_filing_in_use():
    filings = [sf1_row("AAPL", "ART", "2024-11-01", "2024-09-28", "2024-09-30", roe=1.6, currentratio=0.87,
                       grossmargin=0.46, netmargin=0.24, ncfo=118, capex=-9.4)]
    got = _daily(filings, ["2024-11-04"], "art_roe, art_currentratio, art_grossmargin, art_netmargin, art_datekey")
    assert got["2024-11-04"] == ("1.6", "0.87", "0.46", "0.24", "2024-11-01")


# --- rule 5: the restated split keeps every delivered column ----------------------

DELIVERY = "177-schema-screener_fundamentals_daily.sql"
RESTATED = "15-schema-daily_fundamentals_restated.sql"
ART_RATINGS_INPUTS = {"art_roe", "art_currentratio", "art_grossmargin", "art_netmargin"}


def _table_columns(file_name, table, text=None):
    text = text or (SCHEMA / file_name).read_text(encoding="utf-8")
    body = text[text.index(f"CREATE TABLE IF NOT EXISTS {table}\n"):]
    return re.findall(r"^    `(\w+)` ", body[: body.index("\n)\n")], re.M)


@pytest.mark.parametrize("key, looked_up", [("ticker", {}), ("permaticker", {"admitted_tickers": ["permaticker", "ticker"]})])
def test_the_delivery_reads_each_column_from_exactly_one_of_the_two_tables(key, looked_up):
    text = keyed_text("screener_fundamentals_daily", key)
    assert f"\nORDER BY ({key}, date)\n" in text
    pit = set(_table_columns(DAILY, "daily_fundamentals")) - {"build_id"}
    restated = set(_table_columns(RESTATED, "daily_fundamentals_restated")) - {"build_id"}
    keys = {"ticker", "date", "lastupdated"}
    assert len(restated - keys) == 90
    assert not (pit & restated) - keys
    delivered = set(_table_columns(DELIVERY, "screener_fundamentals_daily", text)) - {"build_id"}
    # Every column of both tables is delivered, the six facts with them; the ratings' ART inputs are not (ADR 0106).
    # The new key adds its own column, looked up by ticker in the gate, and nothing else.
    assert delivered == (pit - ART_RATINGS_INPUTS) | restated | {key}
    reads = dict(_config(DELIVERY, text)["reads"])
    assert {t: reads.pop(t) for t in list(reads) if t == "admitted_tickers"} == looked_up
    assert set(reads) == {"daily_fundamentals", "daily_fundamentals_restated"}
    assert set(reads["daily_fundamentals"]) == pit - keys - ART_RATINGS_INPUTS
    assert set(reads["daily_fundamentals_restated"]) == restated - keys


def _create_tables(*file_names):
    out = []
    for name in file_names:
        text = (SCHEMA / name).read_text(encoding="utf-8")
        start = text.index("CREATE TABLE IF NOT EXISTS")
        # A column comment can hold a semicolon: the statement ends after its ENGINE clause.
        out.append(text[start: text.index(";", text.index("\nENGINE", start)) + 1] + "\n")
    return out


@needs_local
@pytest.mark.parametrize("key, value", [("ticker", "AAPL"), ("permaticker", "id-AAPL")])
def test_the_restated_table_and_the_delivery_run_together(key, value):
    setup = [
        SF1_DDL, DAILY_METRICS_DDL, TICKERS_DDL.replace("'AAA'", "'AAPL'", 1), _sessions("AAPL", ["2024-11-01", "2024-11-04"]),
        *_create_tables("12-schema-mrq.sql", "13-schema-mrt.sql", "14-schema-mry.sql",
                        "169-schema-mrq_derived.sql", "170-schema-mrt_derived.sql", "171-schema-mry_derived.sql"),
        "INSERT INTO mrt (ticker, date, roe) VALUES ('AAPL', '2024-09-30', 1.5);\n",
        sf1_row("AAPL", "ARQ", "2024-11-01", "2024-09-28", "2024-09-30", revenue=94.9),
        sf1_row("AAPL", "ART", "2024-11-01", "2024-09-28", "2024-09-30", ncfo=118, capex=-9.4),
        fill(AS_REPORTED["arq"]), fill(AS_REPORTED["ary"]), fill(AS_REPORTED["art"]),
        fill(ARQ_DERIVED), fill(ARY_DERIVED), fill(ART_DERIVED),
        fill("172-schema-ary_derived_restated.sql"), fill("173-schema-art_derived_restated.sql"),
        fill(DAILY), fill(RESTATED),
        fill(DELIVERY, text=keyed_text("screener_fundamentals_daily", key)),
    ]
    got = rows(setup, f"SELECT {key}, date, arq_revenue, arq_datekey, mrt_roe, sector, art_capex_to_ocf_industry_rank "
                      "FROM screener_fundamentals_daily FINAL ORDER BY date")
    # The restated MRT value shows from its period end, as before; the ARQ filing from the session after it.
    assert got == [
        (value, "2024-11-01", "\\N", "\\N", "1.5", "Tech", "0"),
        (value, "2024-11-04", "94.9", "2024-11-01", "1.5", "Tech", "0"),
    ]
