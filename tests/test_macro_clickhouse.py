"""Load the macro module's tables in test ClickHouse and read them back."""

from __future__ import annotations

import io
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from uuid import uuid4

import pytest

from sigmarail.config import app_config, get_schema_files
from sigmarail.database import _split_sql_statements, get_client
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


def _series() -> str:
    return f"ZZ{uuid4().hex[:10].upper()}"


@pytest.fixture
def test_mode_config(tmp_path, monkeypatch) -> None:
    """Make ``--mode test`` an accepted choice for the entry point on a machine with no test config.

    The run keeps the connection the test session already holds: the mode does not change. The file
    is empty, so if it were ever read, test mode would refuse its default database, ``sigmarail``.
    """
    assert app_config.mode == "test"
    (tmp_path / "config-test.yaml").write_text("", encoding="utf-8")
    monkeypatch.setenv("SIGMARAIL_HOME", str(tmp_path))


def _fake_fred(monkeypatch, bodies: dict[str, str | None]) -> list[tuple[str, float]]:
    """Replace the network: each series answers its body, or fails when its body is None."""
    calls: list[tuple[str, float]] = []

    def urlopen(url: str, timeout: float):
        calls.append((url, timeout))
        body = bodies[url.split("id=", 1)[1].split("&", 1)[0]]
        if body is None:
            raise urllib.error.URLError("network down")
        return io.BytesIO(body.encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.delenv(fred_rates.SERIES_ENV, raising=False)
    return calls


def _lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("series=")]


def _values(client, series: str) -> list[tuple]:
    return client.query(
        "SELECT date, value, available_date FROM ext_macro_rates_daily FINAL "
        "WHERE series_id = {s:String} ORDER BY date",
        parameters={"s": series},
    ).result_rows


FIRST_FILE_ROWS = [
    (date(2025, 7, 2), 3.80, date(2025, 7, 3)),
    (date(2025, 7, 3), 3.85, date(2025, 7, 7)),
    (date(2025, 7, 7), 3.90, date(2025, 7, 9)),
    (date(2025, 7, 9), 3.95, date(2025, 7, 10)),
    (date(2025, 7, 10), 4.00, date(2025, 7, 11)),
    (date(2025, 7, 11), 4.05, date(2025, 7, 14)),
]


def test_rates_entry_point_reports_a_failed_series_and_still_loads_the_next(
    global_client, monkeypatch, capsys, test_mode_config,
) -> None:
    _apply_macro_schema(global_client)
    failing, loading = _series(), _series()
    calls = _fake_fred(monkeypatch, {failing: None, loading: FIRST_FILE.format(series=loading)})

    code = macro.main(["rates", "--mode", "test", "--series", failing, "--series", loading, "--write"])

    out = capsys.readouterr()
    assert code == 1
    assert _lines(out.err) == [f"series={failing} error=<urlopen error network down>"]
    assert _lines(out.out) == [
        f"series={loading} mode=inserted fetched_from=full rows_fetched=8 rows_missing=2 "
        "rows_written=6 latest_date=2025-07-11"
    ]
    assert calls == [
        (f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={failing}", 60),
        (f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={loading}", 60),
    ]
    assert _values(global_client, failing) == []
    assert _values(global_client, loading) == FIRST_FILE_ROWS


def test_rates_entry_point_loads_then_restarts_near_the_latest_date(
    global_client, monkeypatch, capsys, test_mode_config,
) -> None:
    _apply_macro_schema(global_client)
    series = _series()
    bodies = {series: FIRST_FILE.format(series=series)}
    _fake_fred(monkeypatch, bodies)
    argv = ["rates", "--mode", "test", "--series", series.lower(), "--write"]

    assert macro.main(argv) == 0
    assert _lines(capsys.readouterr().out) == [
        f"series={series} mode=inserted fetched_from=full rows_fetched=8 rows_missing=2 "
        "rows_written=6 latest_date=2025-07-11"
    ]

    bodies[series] = SECOND_FILE.format(series=series)
    assert macro.main(argv) == 0
    assert _lines(capsys.readouterr().out) == [
        f"series={series} mode=inserted fetched_from=2025-07-01 rows_fetched=10 rows_missing=3 "
        "rows_written=7 latest_date=2025-07-15"
    ]
    assert _values(global_client, series) == FIRST_FILE_ROWS[:-1] + [
        (date(2025, 7, 11), 4.05, date(2025, 7, 15)),
        (date(2025, 7, 15), 4.10, date(2025, 7, 16)),
    ]


def test_rates_dry_run_writes_nothing(
    global_client, monkeypatch, capsys, test_mode_config,
) -> None:
    _apply_macro_schema(global_client)
    series = _series()
    _fake_fred(monkeypatch, {series: FIRST_FILE.format(series=series)})

    assert macro.main(["rates", "--mode", "test", "--series", series]) == 0

    assert _lines(capsys.readouterr().out) == [
        f"series={series} mode=dry-run fetched_from=full rows_fetched=8 rows_missing=2 "
        "rows_written=0 latest_date=2025-07-11"
    ]
    assert _values(global_client, series) == []


def test_rates_entry_point_refuses_an_empty_or_header_only_answer(
    global_client, monkeypatch, capsys, test_mode_config,
) -> None:
    _apply_macro_schema(global_client)
    empty, header_only = _series(), _series()
    _fake_fred(monkeypatch, {empty: "", header_only: f"observation_date,{header_only}\n"})

    code = macro.main(["rates", "--mode", "test", "--series", empty, "--series", header_only, "--write"])

    out = capsys.readouterr()
    assert code == 1
    assert _lines(out.err) == [
        f"series={empty} error=expected header observation_date,{empty}; got an empty file",
        f"series={header_only} error=FRED returned no observations for {header_only}",
    ]
    assert _lines(out.out) == []
    assert _values(global_client, empty) == []
    assert _values(global_client, header_only) == []


def test_rates_load_refuses_a_database_without_the_rates_table(global_client) -> None:
    database = f"sigmarail_test_no_macro_{uuid4().hex[:8]}"
    global_client.command(f"CREATE DATABASE {database}")
    client = get_client(database=database)
    fetched: list[str] = []
    try:
        with pytest.raises(RuntimeError) as refused:
            fred_rates.load_series(client, "ZZRATE", write=True, fetch=fetched.append)
    finally:
        client.close()
        global_client.command(f"DROP DATABASE IF EXISTS {database}")

    assert str(refused.value) == (
        "ext_macro_rates_daily does not exist in the selected database; "
        "apply the macro module schema first (sigmarail-schema --module macro --apply)"
    )
    assert fetched == []
