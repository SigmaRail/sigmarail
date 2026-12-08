"""Tests for Stock Introspection endpoint and calculations."""
import os
import django
import pytest

import pytest
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from rest_framework.test import APIClient
from screens import stock_introspection


@pytest.mark.django_db
def test_stock_overview_endpoint_validation():
    client = APIClient()
    # Missing ticker
    res = client.get("/api/screens/stock-overview?as_of=2026-06-15")
    assert res.status_code == 400
    # Missing as_of
    res = client.get("/api/screens/stock-overview?ticker=NVDA")
    assert res.status_code == 400


def test_stock_introspection_uses_publication_time_and_dated_classification():
    from pathlib import Path

    assert callable(stock_introspection.append_missing_quarterly_actuals)
    source = (Path(__file__).parents[1] / "screens" / "stock_introspection.py").read_text()
    assert "available_at <= toDateTime64" in source
    assert "ASOF LEFT JOIN ticker_classification_daily" not in source
    assert "argMax(industry, lastupdated)" in source
    assert "cls.sector AS sector, cls.industry AS industry" in source
    assert "date != toDate('1970-01-01')" in source
    assert "lastupdated <= toDateTime64" in source


def test_optional_estimates_table_failure_removes_join_but_preserves_null_fields(monkeypatch):
    class QueryResult:
        def __init__(self, rows=(), columns=()):
            self.result_rows = rows
            self.column_names = columns

    class ClickHouseError(Exception):
        code = 60

    class Client:
        def __init__(self):
            self.calls = []

        def query(self, sql, parameters=None):
            self.calls.append((sql, parameters))
            if "SELECT\n        p.ticker" in sql:
                assert "ext_analyst_estimates_screener_estimates_daily" not in sql
                assert "CAST(NULL, 'Nullable(Float64)') AS eps_cq_mean" in sql
                assert "CAST(NULL, 'Nullable(Int8)') AS eps_beat_flag" in sql
                return QueryResult([], [])
            if "SELECT date FROM screener_price_tech_daily" in sql and "ORDER BY date DESC LIMIT 1" in sql:
                if len(self.calls) > 4:
                    return QueryResult([])
                return QueryResult([(datetime.date(2026, 11, 19),)])
            if "SELECT max(date) FROM ext_analyst_estimates" in sql:
                raise ClickHouseError("UNKNOWN_TABLE")
            raise AssertionError(f"unexpected query: {sql[:80]}")

    import datetime

    client = Client()
    with pytest.raises(ValueError, match="No market data found"):
        stock_introspection.get_stock_introspection(
            client, "ULCC", "2026-11-19", history_days=30, include_dossier=False
        )
    assert any("FROM screener_price_tech_daily p FINAL" in sql for sql, _ in client.calls)


def test_optional_estimates_only_swallows_unknown_table_errors():
    class Client:
        def query(self, sql, parameters=None):
            if "SELECT\n        p.ticker" in sql:
                return type("Result", (), {"result_rows": []})()
            if "SELECT date FROM screener_price_tech_daily" in sql:
                return type("Result", (), {"result_rows": [(datetime.date(2026, 11, 19),)]})()
            if "SELECT max(date) FROM ext_analyst_estimates" in sql:
                raise RuntimeError("ClickHouse server unavailable")
            raise AssertionError("unexpected follow-up query")

    import datetime

    with pytest.raises(RuntimeError, match="server unavailable"):
        stock_introspection.get_stock_introspection(
            Client(), "ULCC", "2026-11-19", history_days=30, include_dossier=False
        )



@pytest.mark.django_db
@pytest.mark.skip(
    reason=(
        "The stock overview requires joined, populated screener history and estimate fixtures; "
        "the lightweight test database does not materialize that dataset."
    )
)
def test_stock_overview_happy_path():
    client = APIClient()
    res = client.get("/api/screens/stock-overview?ticker=NVDA&as_of=2026-06-15&history_days=100&forward_days=30")
    assert res.status_code == 200
    data = res.json()
    assert data["ticker"] == "NVDA"
    assert data["as_of"] == "2026-06-15"
    assert "as_of_kpis" in data
    assert "trend_template" in data
    assert len(data["trend_template"]["items"]) == 8
    assert "chart_series" in data
    assert len(data["chart_series"]) > 0
    assert "forward_stats" in data
    assert "quarterly_growth" in data
    assert "annual_growth" in data
    assert isinstance(data["annual_growth"], list)
    # Multi-year reported quarters + up to 2 street estimate columns
    assert 8 <= len(data["quarterly_growth"]) <= 32
    if data.get("earnings_events"):
        assert "surprise_pct" in data["earnings_events"][0]
    kpis = data["as_of_kpis"]
    # Street means may be null for sparse history, but keys should be present when L7 joined
    assert "close" in kpis
    assert "stage_code" in kpis
    assert "stage_duration" in kpis


import datetime  # noqa: E402


class _RecordingClient:
    """Records every query; answers the snapshot with one row and everything else with none."""

    def __init__(self):
        self.calls = []

    def query(self, sql, parameters=None):
        self.calls.append((sql, dict(parameters or {})))
        if "SELECT\n        p.ticker" in sql:
            columns = ["ticker", "date", "close", "high_52w", "low_52w", "sma50d", "sma150d", "sma200d"]
            row = ("ODD'T", datetime.date(2026, 12, 4), 10.0, 12.0, 6.0, 9.0, 8.5, 8.0)
            return type("Result", (), {"result_rows": [row], "column_names": columns})()
        return type("Result", (), {"result_rows": [], "column_names": []})()


def _overview_calls(ticker="odd't", **kwargs):
    client = _RecordingClient()
    stock_introspection.get_stock_introspection(client, ticker, "2026-12-04", **kwargs)
    return client.calls


def test_the_chart_series_binds_the_ticker_and_first_date_as_parameters():
    """#531: no ticker or date is written into the series SQL; both are bound parameters."""
    calls = _overview_calls(history_days=30, include_dossier=False)
    series = [(sql, params) for sql, params in calls if "AS rs_line" in sql]
    assert len(series) == 1
    sql, params = series[0]
    assert "ODD" not in sql and "2026-11-04" not in sql
    assert params == {"ticker": "ODD'T", "min_date": "2026-11-04"}
    assert sql.count("%(min_date)s") == 3


def test_the_chart_series_without_a_history_bound_reads_every_date():
    sql, params = next((s, p) for s, p in _overview_calls(history_days=10000, include_dossier=False)
                       if "AS rs_line" in s)
    assert "min_date" not in sql and params == {"ticker": "ODD'T"}
    assert "ODD" not in sql


def test_an_out_of_range_history_bound_reads_every_date_instead_of_failing():
    sql, params = next((s, p) for s, p in _overview_calls(history_days=-3000000, include_dossier=False)
                       if "AS rs_line" in s)
    assert "min_date" not in sql and params == {"ticker": "ODD'T"}


def test_value_reads_of_replacing_tables_are_deduplicated():
    """#531: every read of a ReplacingMergeTree table's values uses FINAL, so a load never
    sees duplicate rows that haven't merged yet. Latest-date lookups and the classification
    lookup (argMax by lastupdated) are unaffected by duplicates and stay as they are."""
    import re

    replacing = ("screener_price_tech_daily", "screener_fundamentals_daily",
                 "screener_forecast_models_daily", "daily_valuation")
    calls = _overview_calls(history_days=30, include_dossier=True)
    reads = 0
    for sql, _ in calls:
        if re.search(r"SELECT (max\()?date\)? FROM", sql):
            continue
        for table in replacing:
            for match in re.finditer(rf"(?:FROM|JOIN) {table}\b([^\n]*)", sql):
                reads += 1
                assert "FINAL" in match.group(1), f"{table} read without FINAL: {match.group(0)}"
    assert reads >= 8


def test_the_snapshot_reads_only_the_tickers_classification():
    """#524: the as-of snapshot's classification subquery is filtered to the one ticker. Unfiltered,
    it grouped every ticker's classification history (about 12 million rows) into the ASOF join
    on every chart open, which took about 7 s."""
    class Client:
        def __init__(self):
            self.snapshot = None

        def query(self, sql, parameters=None):
            if "SELECT\n        p.ticker" in sql:
                self.snapshot = (sql, parameters)
                return type("Result", (), {"result_rows": [], "column_names": []})()
            return type("Result", (), {"result_rows": []})()

    client = Client()
    with pytest.raises(ValueError, match="No market data found"):
        stock_introspection.get_stock_introspection(
            client, "aapl", "2026-12-04", history_days=30, include_dossier=False
        )
    sql, parameters = client.snapshot
    classification = sql[sql.index("ASOF LEFT JOIN ("):sql.index(") cls ON")]
    assert "FROM ticker_classification_daily" in classification
    assert "WHERE ticker = %(ticker)s" in classification
    assert parameters["ticker"] == "AAPL"


class _OverviewClient:
    """Answers the snapshot with one row and every other query with no rows."""

    def __init__(self, snapshot_columns, snapshot_row):
        self.snapshot_columns = snapshot_columns
        self.snapshot_row = snapshot_row
        self.calls = []

    def query(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        if "SELECT\n        p.ticker" in sql:
            rows, columns = [self.snapshot_row], self.snapshot_columns
        else:
            rows, columns = [], []
        return type("Result", (), {"result_rows": rows, "column_names": columns})()


def test_the_snapshot_names_the_joined_columns_it_reads():
    """#568: screener_price_tech_daily also has marketcap, sector and industry columns, so
    ClickHouse named the joined ones "dv.marketcap", "cls.sector" and "cls.industry"; as_of_kpis
    had no marketcap and the overview showed "General". The snapshot names each one."""
    import datetime

    client = _OverviewClient(
        ["ticker", "date", "sector", "industry", "close", "marketcap", "pe", "ps"],
        ("AAPL", datetime.date(2026, 12, 4), "Technology", "Consumer Electronics",
         345.87, 5026245.8, 38.0, 10.5),
    )
    out = stock_introspection.get_stock_introspection(
        client, "AAPL", "2026-12-04", history_days=10, include_dossier=False
    )
    snapshot_sql = next(sql for sql, _ in client.calls if "SELECT\n        p.ticker" in sql)
    assert "dv.marketcap AS marketcap, dv.pe AS pe, dv.ps AS ps" in snapshot_sql
    assert "cls.sector AS sector, cls.industry AS industry" in snapshot_sql
    assert (out["sector"], out["industry"]) == ("Technology", "Consumer Electronics")
    kpis = out["as_of_kpis"]
    assert (kpis["marketcap"], kpis["pe"], kpis["ps"]) == (5026245.8, 38.0, 10.5)


def test_peers_take_each_tickers_latest_classification_without_grouping_its_history():
    """#568: the peers query grouped every ticker's classification history by date for an ASOF
    join (1-4 s). Each ticker's latest snapshot on or before as_of, by (date, lastupdated), is the
    same row, grouped by ticker alone."""
    import datetime

    client = _OverviewClient(["ticker", "date", "close"], ("AAPL", datetime.date(2026, 12, 4), 345.87))
    stock_introspection.get_stock_introspection(
        client, "AAPL", "2026-12-04", history_days=10, include_dossier=True
    )
    peers = [sql for sql, _ in client.calls if "ORDER BY (p.close * p.avg_vol_20d) DESC" in sql]
    assert len(peers) == 2  # no peers came back, so the sector fallback ran too
    for sql in peers:
        joined = sql[sql.index("JOIN (\n"):sql.index(") c ON")]
        assert "ASOF" not in sql[: sql.index("JOIN (\n")].split("\n")[-1]
        assert "argMax(industry, (date, lastupdated)) AS industry" in joined
        assert "argMax(sector, (date, lastupdated)) AS sector" in joined
        assert "GROUP BY ticker\n" in joined
        assert "date <= toDate(%(as_of)s)" in joined
        assert "lastupdated <= toDateTime64" in joined
        assert ") c ON c.ticker = p.ticker\n" in sql
