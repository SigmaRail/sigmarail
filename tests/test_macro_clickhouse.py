"""Load the macro module's tables in test ClickHouse and read them back."""

from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import uuid4

from sigmarail.config import get_schema_files
from sigmarail.database import _split_sql_statements
from sigmarail.features import fred_rates, macro
from sigmarail.query import query_dataset

UTC = timezone.utc

FIRST_FILE = (
    "observation_date,{series}\n"
    "2025-07-02,3.80\n"
    "2025-07-03,3.85\n"
    "2025-07-04,\n"
    "2025-07-07,3.90\n"
    "2025-07-08,.\n"
    "2025-07-09,3.95\n"
    "2025-07-10,4.00\n"
    "2025-07-11,4.05\n"
)
# What FRED returns for the restart window a few days later: Monday 2025-07-14 turns out to be
# a blank row, so the Friday value is first usable on Tuesday, and Tuesday has a value.
SECOND_FILE = (
    "observation_date,{series}\n"
    "2025-07-02,3.80\n"
    "2025-07-03,3.85\n"
    "2025-07-04,\n"
    "2025-07-07,3.90\n"
    "2025-07-08,.\n"
    "2025-07-09,3.95\n"
    "2025-07-10,4.00\n"
    "2025-07-11,4.05\n"
    "2025-07-14,\n"
    "2025-07-15,4.10\n"
)


def _apply_macro_schema(client) -> None:
    database = client.query("SELECT currentDatabase()").result_rows[0][0]
    assert database == "sigmarail_test", f"Refusing integration test against {database!r}"
    for path in get_schema_files(modules=["macro"]):
        if path.parent.name == "macro":
            for statement in _split_sql_statements(path.read_text(encoding="utf-8")):
                client.command(statement)


def _stored(client, series: str) -> list[tuple]:
    return client.query(
        "SELECT date, value, available_date, toUnixTimestamp(loaded_at) "
        "FROM ext_macro_rates_daily FINAL WHERE series_id = {s:String} ORDER BY date",
        parameters={"s": series},
    ).result_rows


def test_rates_load_restarts_near_the_latest_date_and_a_rerun_keeps_one_row_per_day(global_client) -> None:
    _apply_macro_schema(global_client)
    series = f"ZZ{uuid4().hex[:10].upper()}"
    requested: list[str] = []

    def fetch(text: str):
        def _fetch(url: str) -> str:
            requested.append(url)
            return text.format(series=series)
        return _fetch

    first = fred_rates.load_series(
        global_client, series, write=True, fetch=fetch(FIRST_FILE), now=datetime(2025, 7, 12, 1, 0, tzinfo=UTC),
    )
    assert first == {
        "series_id": series,
        "start_date": None,
        "rows_fetched": 8,
        "rows_missing": 2,
        "rows_written": 6,
        "latest_date": date(2025, 7, 11),
    }
    first_time = 1752282000  # 2025-07-12 01:00 UTC
    assert _stored(global_client, series) == [
        (date(2025, 7, 2), 3.80, date(2025, 7, 3), first_time),
        (date(2025, 7, 3), 3.85, date(2025, 7, 7), first_time),
        (date(2025, 7, 7), 3.90, date(2025, 7, 9), first_time),
        (date(2025, 7, 9), 3.95, date(2025, 7, 10), first_time),
        (date(2025, 7, 10), 4.00, date(2025, 7, 11), first_time),
        (date(2025, 7, 11), 4.05, date(2025, 7, 14), first_time),
    ]

    second = fred_rates.load_series(
        global_client, series, write=True, fetch=fetch(SECOND_FILE), now=datetime(2025, 7, 16, 1, 0, tzinfo=UTC),
    )
    assert second["start_date"] == date(2025, 7, 1)
    assert (second["rows_fetched"], second["rows_written"], second["latest_date"]) == (10, 7, date(2025, 7, 15))
    third = fred_rates.load_series(
        global_client, series, write=True, fetch=fetch(SECOND_FILE), now=datetime(2025, 7, 17, 1, 0, tzinfo=UTC),
    )
    assert third["start_date"] == date(2025, 7, 5)
    assert requested == [
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}",
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd=2025-07-01",
        f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd=2025-07-05",
    ]
    third_time = 1752714000  # 2025-07-17 01:00 UTC
    assert _stored(global_client, series) == [
        (date(2025, 7, 2), 3.80, date(2025, 7, 3), third_time),
        (date(2025, 7, 3), 3.85, date(2025, 7, 7), third_time),
        (date(2025, 7, 7), 3.90, date(2025, 7, 9), third_time),
        (date(2025, 7, 9), 3.95, date(2025, 7, 10), third_time),
        (date(2025, 7, 10), 4.00, date(2025, 7, 11), third_time),
        (date(2025, 7, 11), 4.05, date(2025, 7, 15), third_time),
        (date(2025, 7, 15), 4.10, date(2025, 7, 16), third_time),
    ]

    # The core query API serves the same rows for one series over a date range.
    result = query_dataset(
        {
            "version": 1,
            "module_id": "sigmarail.macro",
            "dataset_id": "sigmarail.macro.ext_macro_rates_daily",
            "select": [
                {"field_id": "sigmarail.field.ext_macro_rates_daily.date.date"},
                {"field_id": "sigmarail.field.ext_macro_rates_daily.value.value"},
            ],
            "start_date": "2025-07-03",
            "end_date": "2025-07-10",
            "where": {
                "op": "eq",
                "field_id": "sigmarail.field.ext_macro_rates_daily.series_id.series_id",
                "value": series,
            },
            "order_by": [{"field_id": "sigmarail.field.ext_macro_rates_daily.date.date", "direction": "asc"}],
            "limit": 10,
        },
        client=global_client,
    )
    assert result["module_id"] == "sigmarail.macro"
    assert result["columns"] == ["date", "value"]
    assert result["rows"] == [
        {"date": "2025-07-03", "value": 3.85},
        {"date": "2025-07-07", "value": 3.90},
        {"date": "2025-07-09", "value": 3.95},
        {"date": "2025-07-10", "value": 4.00},
    ]


def test_economic_load_run_twice_keeps_one_row_per_day(global_client, monkeypatch) -> None:
    _apply_macro_schema(global_client)
    # Quarterly real GDP 100 -> 101 is (1.01**4 - 1) * 100 = 4.060401% annualized; monthly CPI
    # 100 -> 103 a year later is 3% year over year: growth up and inflation at or above 2%.
    observations = {
        macro.GDP_SERIES: {date(2023, 1, 1): 100.0, date(2023, 4, 1): 101.0},
        macro.CPI_SERIES: {date(2022, 4, 1): 100.0, date(2023, 4, 1): 103.0},
    }
    monkeypatch.setattr(macro, "fetch_fred_series", lambda series_id: observations[series_id])

    class _Today(date):
        @classmethod
        def today(cls):
            return cls(2023, 4, 5)

    monkeypatch.setattr(macro, "date", _Today)

    assert macro.load(global_client) == {"cpi_obs": 2, "gdp_obs": 2, "daily_rows": 5}
    assert macro.load(global_client) == {"cpi_obs": 2, "gdp_obs": 2, "daily_rows": 5}

    rows = global_client.query(
        "SELECT date, real_gdp_qoq, cpi_yoy, regime_quadrant FROM ext_macro_economic_daily ORDER BY date"
    ).result_rows
    assert rows == [
        (date(2023, 4, day), 4.0604, 3.0, "reflation") for day in range(1, 6)
    ]
