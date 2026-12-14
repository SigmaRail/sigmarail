"""Parse FRED daily rate files and date each value by when it can be used."""

from __future__ import annotations

from datetime import date

import pytest

from sigmarail.features import fred_rates

# Synthetic file in FRED's layout: a weekday holiday is listed with an empty value, and FRED
# also writes "." for a missing observation. 2025-07-04 is a Friday; 2025-07-08 a Tuesday.
SYNTHETIC_CSV = (
    "observation_date,ZZRATE\n"
    "2025-07-02,3.80\n"
    "2025-07-03,3.85\n"
    "2025-07-04,\n"
    "2025-07-07,3.90\n"
    "2025-07-08,.\n"
    "2025-07-09,3.95\n"
    "2025-07-10,4.00\n"
    "2025-07-11,4.05\n"
)


def test_parser_keeps_values_and_lists_blank_and_dot_rows_as_missing() -> None:
    parsed = fred_rates.parse_fred_csv(SYNTHETIC_CSV, "ZZRATE")

    assert parsed.series_id == "ZZRATE"
    assert parsed.values == {
        date(2025, 7, 2): 3.80,
        date(2025, 7, 3): 3.85,
        date(2025, 7, 7): 3.90,
        date(2025, 7, 9): 3.95,
        date(2025, 7, 10): 4.00,
        date(2025, 7, 11): 4.05,
    }
    assert parsed.missing == frozenset({date(2025, 7, 4), date(2025, 7, 8)})


def test_parser_refuses_a_value_that_is_neither_a_number_nor_missing() -> None:
    with pytest.raises(ValueError, match=r"line 3: ZZRATE value 'N/A' on 2025-07-03 is not a number"):
        fred_rates.parse_fred_csv("observation_date,ZZRATE\n2025-07-02,3.80\n2025-07-03,N/A\n", "ZZRATE")


def test_parser_refuses_a_file_for_another_series() -> None:
    with pytest.raises(ValueError, match=r"expected header observation_date,ZZRATE; got observation_date,DGS10"):
        fred_rates.parse_fred_csv("observation_date,DGS10\n2025-07-02,3.80\n", "ZZRATE")


def test_rows_are_available_on_the_next_weekday_the_series_lists_a_value_for() -> None:
    parsed = fred_rates.parse_fred_csv(SYNTHETIC_CSV, "ZZRATE")

    assert {d: fred_rates.next_available_date(d, parsed.missing) for d in parsed.values} == {
        date(2025, 7, 2): date(2025, 7, 3),   # Wednesday -> Thursday
        date(2025, 7, 3): date(2025, 7, 7),   # Thursday -> skips the blank Friday and the weekend
        date(2025, 7, 7): date(2025, 7, 9),   # Monday -> skips the "." Tuesday
        date(2025, 7, 9): date(2025, 7, 10),  # Wednesday -> Thursday
        date(2025, 7, 10): date(2025, 7, 11),  # Thursday -> Friday
        date(2025, 7, 11): date(2025, 7, 14),  # last row, a Friday -> the next Monday
    }


def test_series_list_defaults_to_dgs2_and_reads_the_environment() -> None:
    assert fred_rates.series_from_environment({}) == ["DGS2"]
    assert fred_rates.series_from_environment({"SIGMARAIL_FRED_SERIES": " dgs2, DGS10,DGS2 "}) == ["DGS2", "DGS10"]
    with pytest.raises(ValueError, match=r"invalid FRED series id 'DGS2&COSD=1900-01-01'"):
        fred_rates.series_from_environment({"SIGMARAIL_FRED_SERIES": "DGS2&cosd=1900-01-01"})


def test_fetch_url_restarts_at_the_given_date() -> None:
    assert fred_rates.fred_url("DGS2", None) == "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2"
    assert fred_rates.fred_url("DGS2", date(2025, 7, 1)) == (
        "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2&cosd=2025-07-01"
    )
