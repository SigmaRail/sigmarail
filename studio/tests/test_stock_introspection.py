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


class _StockClient:
    """Answers the snapshot, the chart series and the forecast row; every other query has no rows."""

    def __init__(self, snapshot, bars, forecast_row=None):
        self.snapshot, self.bars, self.forecast_row = snapshot, bars, forecast_row

    def query(self, sql, parameters=None):
        rows, columns = [], []
        if "SELECT\n        p.ticker" in sql:
            rows, columns = [tuple(self.snapshot.values())], list(self.snapshot)
        elif "AS rs_line" in sql:
            rows = self.bars
        elif "date = toDate(%(as_of)s) AND model_type" in sql and self.forecast_row:
            rows = [self.forecast_row]
        return type("Result", (), {"result_rows": rows, "column_names": columns})()


def _bar(n, open_=10.0, high=12.0, low=8.0, close=10.0, volume=1000.0, *, sma20d=None, ema21d=None, eps=None):
    """One chart row, in the order the chart query selects its 20 columns."""
    return (_day(n), open_, high, low, close, volume, None, sma20d, None, None, ema21d, None, None,
            None, None, eps, None, None, None, None)


def _stock(bars, *, as_of=1, forecast_row=None, **snapshot):
    client = _StockClient({"ticker": "ZZQ", "date": _day(as_of), **snapshot}, bars, forecast_row)
    return stock_introspection.get_stock_introspection(
        client, "ZZQ", _day(as_of).isoformat(), history_days=30, include_dossier=False
    )


def test_a_missing_21_day_ema_is_unknown_not_the_20_day_average():
    """#1102: a 20-day simple average was served as the 21-day EMA."""
    out = _stock([_bar(1, sma20d=9.5), _bar(2, sma20d=9.6, ema21d=9.8)], as_of=2,
                 close=10.0, sma20d=9.6, ema21d=None)
    assert [(c["sma20"], c["ema21"]) for c in out["chart_series"]] == [(9.5, None), (9.6, 9.8)]
    assert (out["as_of_kpis"]["sma20d"], out["as_of_kpis"]["ema21d"]) == (9.6, None)


def test_a_day_without_a_stored_price_has_no_candle_at_zero():
    """#1102: a missing price or volume was served as 0. A stored 0 volume stays 0."""
    out = _stock([_bar(1, None, None, None, None, None), _bar(2, None, 12.0, 8.0, 10.0, 0.0)],
                 as_of=2, close=10.0)
    assert [[c[k] for k in ("time", "open", "high", "low", "close", "volume")] for c in out["chart_series"]] == [
        ["2031-12-01", None, None, None, None, None],
        ["2031-12-02", None, 12.0, 8.0, 10.0, 0.0],
    ]


def test_an_as_of_day_without_a_close_compares_nothing_with_a_price_of_zero():
    """#1102: a missing close read as $0, so the stock was "Significantly Undervalued" at -100%."""
    out = _stock([_bar(1, eps=0.5), _bar(2, None, None, None, None, None, eps=0.5), _bar(3, eps=0.5)],
                 as_of=2, close=None, mrt_epsdil=0.5, sma50d=9.0, sma150d=8.5, sma200d=8.0)
    # 10 / 0.5 = 20x on the priced days, so fair value is 0.5 x 20.
    valuation = out["valuation_forecast"]
    assert [valuation[k] for k in ("fair_value_price", "valuation_spread_pct", "valuation_status")] == [10.0, None, None]
    assert out["trend_template"] is None
    assert out["forecast_calibration"]["origin_price"] is None
    assert out["forward_stats"] == {
        "forward_sessions_available": 1, "return_5d_pct": None, "return_20d_pct": None, "return_60d_pct": None,
        "return_250d_pct": None, "max_gain_pct": None, "max_loss_pct": None,
    }


def test_later_days_without_a_price_are_left_out_of_the_forward_outcome():
    """#1102: a missing later price read as 0, a fall of 100%."""
    unpriced = (None, None, None, None, None)
    out = _stock([_bar(1), _bar(2, high=15.0, low=9.0), _bar(3, *unpriced), _bar(4, high=13.0, low=7.5),
                  _bar(5, high=11.0, low=9.0), _bar(6, *unpriced)], close=10.0)
    # The fifth and last later day has no close; the known highs and lows peak at 15 and bottom at 7.5.
    assert out["forward_stats"] == {
        "forward_sessions_available": 5, "return_5d_pct": None, "return_20d_pct": None, "return_60d_pct": None,
        "return_250d_pct": None, "max_gain_pct": 50.0, "max_loss_pct": -25.0,
    }
    calibration = out["forecast_calibration"]
    assert (calibration["actual_peak_price"], calibration["actual_latest_price"]) == (15.0, None)


def test_later_days_with_no_price_at_all_have_no_forward_outcome():
    out = _stock([_bar(1), _bar(2, None, None, None, None, None)], close=10.0)
    assert (out["forward_stats"]["max_gain_pct"], out["forward_stats"]["max_loss_pct"]) == (None, None)
    assert out["forecast_calibration"]["actual_peak_price"] is None


def test_the_one_year_track_runs_to_day_252_of_the_forecast():
    """#1083: every forecast bar read the last day's number, so the one-year track was never served."""
    out = _stock([_bar(1, eps=0.5)], close=10.0, mrt_epsdil=0.5, forecast_row=(0.0, 0.5, 0.5, 7.5, 10.0, 0.0, 1.0))
    bars = {c["time"]: (c["fwd_track_1y"], c["fwd_track_2y"]) for c in out["chart_series"] if c["is_forecast"]}
    # No growth: 0.5 x 20 on every day. Day 1 is 2 Dec 2031; day 252 is 9 Aug 2032, a Monday.
    assert (bars["2031-12-02"], bars["2032-08-09"]) == ((10.0, 10.0), (10.0, 10.0))
    assert bars["2032-08-10"] == (None, 10.0)
    assert {t for t, (one_year, _) in bars.items() if one_year is not None} == {t for t in bars if t <= "2032-08-09"}


def _trend_checks(**snapshot):
    """The passed checks and the score for a stock at $10 with a rising stack and an RS rating of 80."""
    out = _stock([_bar(1)], close=10.0, sma50d=9.0, sma150d=8.5, sma200d=8.0, high_52w=11.0, low_52w=7.0,
                 rs_rating=80.0, **snapshot)
    template = out["trend_template"]
    return [item["id"] for item in template["items"] if item["passed"]], template["score"], template["all_passed"]


def test_a_rising_200_day_average_passes_its_check():
    """#1451: every other check passes here, so the rising flag is the eighth."""
    assert _trend_checks(sma200d_rising_30d=1) == (
        ["c1", "c2", "c3", "c4", "c5", "c6", "c7", "c8"], "8/8", True)


def test_a_falling_200_day_average_does_not_pass_its_check():
    """#1451: the check passed for any stock that had a 200-day average at all."""
    assert _trend_checks(sma200d_rising_30d=0) == (
        ["c1", "c2", "c4", "c5", "c6", "c7", "c8"], "7/8", False)


def test_a_200_day_average_with_no_rising_flag_does_not_pass_its_check():
    """#1451: a missing flag is not a rising average, whether the column is null or absent."""
    expected = (["c1", "c2", "c4", "c5", "c6", "c7", "c8"], "7/8", False)
    assert _trend_checks(sma200d_rising_30d=None) == expected
    assert _trend_checks() == expected
