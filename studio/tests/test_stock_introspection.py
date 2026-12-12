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


# Earnings the summary cannot know (#1078), on the test ClickHouse. Tickers and the 2031 dates
# are used by no other test, and the rows are removed afterwards.
_SEEDED_TABLES = (
    "screener_price_tech_daily",
    "screener_fundamentals_daily",
    "screener_forecast_models_daily",
    "ticker_classification_daily",
)
# growth, EPS 1y, EPS 2y, 15x target, normal P/E target, CAGR, PEG (exact in Float32)
_FORECAST_ROW = (10.0, 2.25, 2.5, 37.5, 50.0, 10.0, 2.0)
_FORECAST_COLUMNS = ("growth_rate_pct", "fwd_eps_1y", "fwd_eps_2y", "target_price_15x",
                     "target_price_normal_pe", "fwd_cagr_2y_normal_pe", "fwd_peg_ratio")


def _day(n):
    return datetime.date(2031, 12, n)


def _insert(client, table, rows):
    columns = list(rows[0])
    client.insert(table, [[row[c] for c in columns] for row in rows], column_names=columns)


@pytest.fixture
def seeded(global_client):
    """Seeds one ticker's candles as (day, close, trailing EPS, quarter EPS) and returns its summary."""

    def remove():
        for table in _SEEDED_TABLES:
            global_client.command(f"DELETE FROM {table} WHERE ticker LIKE 'ZZQ%'")

    def summary(candles, *, forecast_row=None, peers=(), peer_forecasts=None, as_of_index=-1):
        as_of = _day(candles[as_of_index][0])
        _insert(global_client, "screener_price_tech_daily", [
            {"ticker": "ZZQ", "date": _day(d), "open": close, "high": close, "low": close,
             "close": close, "volume": 1000.0, "category": "Domestic Common Stock"}
            for d, close, _, _ in candles
        ])
        _insert(global_client, "screener_fundamentals_daily", [
            {"ticker": "ZZQ", "date": _day(d), "mrt_epsdil": eps, "mrq_epsdil": mrq}
            for d, _, eps, mrq in candles
        ])
        if forecast_row:
            _insert(global_client, "screener_forecast_models_daily",
                    [{"ticker": "ZZQ", "date": as_of, **dict(zip(_FORECAST_COLUMNS, forecast_row))}])
        if peers:
            _insert(global_client, "ticker_classification_daily", [
                {"ticker": t, "date": _day(1), "sector": "ZZQ Sector", "industry": "ZZQ Industry"}
                for t in ("ZZQ", *peers)
            ])
            _insert(global_client, "screener_price_tech_daily", [
                {"ticker": t, "date": as_of, "close": 50.0, "rs_rating": 80.0, "company_name": "Peer Co",
                 "category": "Domestic Common Stock"}
                for t in peers
            ])
        if peer_forecasts:
            _insert(global_client, "screener_forecast_models_daily",
                    [{"ticker": t, "date": as_of, **row} for t, row in peer_forecasts.items()])
        return stock_introspection.get_stock_introspection(
            global_client, "ZZQ", as_of.isoformat(), history_days=30, include_dossier=bool(peers)
        )

    remove()
    yield summary
    remove()


_UNKNOWN_FORECAST = dict.fromkeys(
    ("growth_rate_pct", "fwd_eps_1y", "fwd_eps_2y", "target_price_15x", "target_price_normal_pe",
     "fwd_cagr_2y_normal_pe", "fwd_cagr_2y_15x", "fwd_peg_ratio")
)


@pytest.mark.parametrize("forecast_row", [None, _FORECAST_ROW], ids=["no forecast row", "stale forecast row"])
def test_a_ticker_without_trailing_earnings_loads_with_its_earnings_values_unknown(seeded, forecast_row):
    """#1078: an unknown trailing EPS raised a TypeError, so the quick look showed an error."""
    out = seeded([(2, 9.0, None, None), (3, 9.5, None, None), (4, 10.0, None, None)],
                 forecast_row=forecast_row)

    assert out["historical_median_pe"] is None
    assert out["valuation_forecast"] == {
        **_UNKNOWN_FORECAST,
        "historical_median_pe": None,
        "ttm_eps": None,
        "fair_value_price": None,
        "valuation_spread_pct": None,
        "valuation_status": None,
    }
    calibration = out["forecast_calibration"]
    assert [calibration[k] for k in
            ("projected_eps_1y", "projected_eps_2y", "projected_target_normal_pe", "expected_cagr_2y")
            ] == [None] * 4
    series = out["chart_series"]
    # The prices are served, and no forecast bars are drawn from an earnings figure nobody has.
    assert [(c["time"], c["close"]) for c in series] == [
        ("2031-12-02", 9.0), ("2031-12-03", 9.5), ("2031-12-04", 10.0)
    ]
    for key in ("eps_trailing_12m", "eps_line_val", "fair_value_15pe", "normal_pe_val"):
        assert [c[key] for c in series] == [None] * 3, key
    assert not any(k.startswith("ghost_") for c in series for k in c)


def test_a_loss_is_served_as_reported_and_nothing_is_projected_from_it(seeded):
    """Earlier profits must not be extrapolated over a later or earlier loss."""
    out = seeded([(1, 8.0, -0.2, -0.05), (2, 20.0, 1.0, 0.25), (3, 40.0, 2.0, 0.5), (4, 10.0, -0.5, -1.0)],
                 forecast_row=_FORECAST_ROW)

    series = out["chart_series"]
    assert [c["eps_trailing_12m"] for c in series] == [-0.2, 1.0, 2.0, -0.5]
    # Both profitable days traded at 20x, so their lines are EPS x 20.
    assert [c["eps_line_val"] for c in series] == [None, 20.0, 40.0, None]
    assert [c.get("fair_value_price") for c in series] == [None, 20.0, 40.0, None]
    assert [[c.get(k) for k in ("fv_band_p30", "fv_band_p10", "fv_band_m10", "fv_band_m30")]
            for c in series] == [[None] * 4, [26.0, 22.0, 18.0, 14.0], [52.0, 44.0, 36.0, 28.0], [None] * 4]
    assert out["valuation_forecast"] == {
        **_UNKNOWN_FORECAST,
        "historical_median_pe": 20.0,
        "ttm_eps": -0.5,
        "fair_value_price": None,
        "valuation_spread_pct": None,
        "valuation_status": None,
    }


def test_a_loss_between_two_profitable_reports_is_not_interpolated_over(seeded):
    # Both profits are quarterly reports, so the days between them are interpolated.
    out = seeded([(1, 20.0, 1.0, 0.25), (2, 10.0, -0.5, -1.0), (3, 40.0, 2.0, 0.5)])

    series = out["chart_series"]
    assert [c["eps_trailing_12m"] for c in series] == [1.0, -0.5, 2.0]
    for key in ("eps_line_val", "normal_pe_val", "fair_value_price"):
        assert [c.get(key) for c in series] == [20.0, None, 40.0], key
    assert [c.get("fair_value_15pe") for c in series] == [15.0, None, 30.0]
    assert [c.get("fv_band_p30") for c in series] == [26.0, None, 52.0]


def test_an_unreported_day_between_or_after_profits_stays_unknown(seeded):
    # The quarter figure changes every day, so each day is a report.
    out = seeded([(1, 20.0, 1.0, 0.25), (2, 20.0, None, 0.3), (3, 40.0, 2.0, 0.5), (4, 40.0, None, 0.6)])

    series = out["chart_series"]
    assert [c["eps_trailing_12m"] for c in series] == [1.0, None, 2.0, None]
    for key in ("eps_line_val", "normal_pe_val", "fair_value_price"):
        assert [c.get(key) for c in series] == [20.0, None, 40.0, None], key
    assert [c.get("fair_value_15pe") for c in series] == [15.0, None, 30.0, None]
    assert [c.get("fv_band_p30") for c in series] == [26.0, None, 52.0, None]


def test_break_even_trailing_earnings_project_nothing(seeded):
    out = seeded([(3, 40.0, 2.0, 0.5), (4, 40.0, 0.0, -0.5)], forecast_row=_FORECAST_ROW)

    assert out["valuation_forecast"] == {
        **_UNKNOWN_FORECAST,
        "historical_median_pe": 20.0,
        "ttm_eps": 0.0,
        "fair_value_price": None,
        "valuation_spread_pct": None,
        "valuation_status": None,
    }
    series = out["chart_series"]
    assert [c["time"] for c in series] == ["2031-12-03", "2031-12-04"]
    assert [c["eps_line_val"] for c in series] == [40.0, None]


def test_earnings_without_a_forecast_row_assume_no_growth_rate(seeded):
    out = seeded([(3, 40.0, 2.0, 0.5), (4, 40.0, 2.0, 0.5)])

    assert out["valuation_forecast"] == {
        **_UNKNOWN_FORECAST,
        "historical_median_pe": 20.0,
        "ttm_eps": 2.0,
        "fair_value_price": 40.0,
        "valuation_spread_pct": 0.0,
        "valuation_status": "Fairly Valued",
    }
    assert [c["time"] for c in out["chart_series"]] == ["2031-12-03", "2031-12-04"]


def test_earnings_with_a_forecast_row_still_project_it(seeded):
    out = seeded([(4, 40.0, 2.0, 0.5)], forecast_row=_FORECAST_ROW)

    assert out["valuation_forecast"] == {
        "growth_rate_pct": 10.0,
        "fwd_eps_1y": 2.25,
        "fwd_eps_2y": 2.5,
        "target_price_15x": 37.5,
        "target_price_normal_pe": 50.0,  # EPS 2y 2.5 x the median multiple 20
        "fwd_cagr_2y_normal_pe": 11.8,  # 40 to 50 over two years
        "fwd_cagr_2y_15x": -3.18,  # 40 to 37.5
        "fwd_peg_ratio": 2.0,
        "historical_median_pe": 20.0,
        "ttm_eps": 2.0,
        "fair_value_price": 40.0,
        "valuation_spread_pct": 0.0,
        "valuation_status": "Fairly Valued",
    }
    # The first session after Thursday 2031-12-04: EPS 2.0 grown 1/252 of a year at 10%, at 20x.
    ahead = next(c for c in out["chart_series"] if c["is_forecast"])
    assert (ahead["time"], ahead["eps_trailing_12m"], ahead["normal_pe_val"]) == ("2031-12-05", 2.001, 40.02)


def test_no_usable_price_to_earnings_history_leaves_the_median_multiple_unknown(seeded):
    """A P/E of 400 is outside the sampled 3x-120x range, so there is no median to apply."""
    out = seeded([(4, 40.0, 0.1, 0.02)], forecast_row=_FORECAST_ROW)

    assert out["historical_median_pe"] is None
    forecast = out["valuation_forecast"]
    assert [forecast[k] for k in
            ("target_price_normal_pe", "fwd_cagr_2y_normal_pe", "fair_value_price",
             "valuation_spread_pct", "valuation_status")] == [None] * 5
    assert (forecast["ttm_eps"], forecast["growth_rate_pct"]) == (0.1, 10.0)
    today = out["chart_series"][0]
    assert (today["eps_line_val"], today["normal_pe_val"], today["fair_value_15pe"]) == (None, None, 1.5)
    ahead = next(c for c in out["chart_series"] if c["is_forecast"])
    assert (ahead["normal_pe_val"], ahead["fv_band_p30"]) == (None, None)
    assert ahead["fair_value_15pe"] == 1.5  # EPS 0.1, one session on, at 15x


def test_each_peer_reads_its_own_forecast_row_or_unknown(seeded):
    """An unmatched join answers ClickHouse's type defaults (zeros and an empty string)."""
    out = seeded([(4, 40.0, 2.0, 0.5)], peers=("ZZQA", "ZZQB", "ZZQC"), peer_forecasts={"ZZQB": {
        "growth_rate_pct": 12.5, "historical_median_pe": 25.0, "target_price_15x": 30.0,
        "target_price_normal_pe": 62.5, "fwd_cagr_2y_normal_pe": 8.5, "valuation_spread_pct": -10.0,
        "valuation_status": "Modestly Undervalued",
    }})

    priced = {"company_name": "Peer Co", "peer_group": "ZZQ Industry", "close": 50.0, "rs_rating": 80.0}
    unknown = dict.fromkeys(
        ("growth_rate_pct", "historical_median_pe", "target_price_15x", "target_price_normal_pe",
         "fwd_cagr_2y_normal_pe", "valuation_spread_pct", "valuation_status")
    )
    assert sorted(out["industry_peers"], key=lambda p: p["ticker"]) == [
        {"ticker": "ZZQA", **priced, **unknown},
        {"ticker": "ZZQB", **priced, "growth_rate_pct": 12.5, "historical_median_pe": 25.0,
         "target_price_15x": 30.0, "target_price_normal_pe": 62.5, "fwd_cagr_2y_normal_pe": 8.5,
         "valuation_spread_pct": -10.0, "valuation_status": "Modestly Undervalued"},
        {"ticker": "ZZQC", **priced, **unknown},
    ]


def test_a_historical_date_without_earnings_compares_later_reports_with_no_forecast(seeded):
    out = seeded([(2, 10.0, None, None), (3, 12.0, 1.0, 0.25), (4, 15.0, 1.0, 0.25)],
                 forecast_row=_FORECAST_ROW, as_of_index=0)

    calibration = out["forecast_calibration"]
    assert (calibration["forward_sessions_evaluated"], calibration["actual_peak_price"]) == (2, 15.0)
    assert calibration["actual_eps_1y"] == 1.0
    assert [calibration[k] for k in
            ("projected_eps_1y", "eps_beat_1y_pct", "projected_target_normal_pe", "target_achieved_pct")
            ] == [None] * 4
