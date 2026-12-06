"""LEAN universe contract lowering and query execution checks."""

from __future__ import annotations

from datetime import date

import pytest


def _request() -> dict:
    return {
        "start_date": "2024-12-31",
        "end_date": "2024-12-31",
        "mode": "detail",
        "export_format": "objects",
        "limit": 300_000,
        "spec": {
            "version": 2,
            "spine": "screener_price_tech_daily",
            "select": ["ticker", "date", "close"],
            "computed": [
                {
                    "alias": "above_50",
                    "kind": "bool",
                    "where": {
                        "type": "gte",
                        "left": {"type": "col", "name": "close"},
                        "right": {"type": "lit", "value": 50},
                    },
                },
                {
                    "alias": "score",
                    "kind": "number",
                    "expr": {
                        "type": "formula",
                        "op": "/",
                        "args": [
                            {"type": "col", "name": "close"},
                            {"type": "lit", "value": 50},
                        ],
                    },
                },
                {"alias": "screen_count", "kind": "number", "sum_aliases": ["above_50"]},
                {"alias": "mean_price", "kind": "number", "mean_available": ["close", "high"]},
            ],
            "where": {
                "type": "eq",
                "left": {"type": "col", "name": "ticker"},
                "right": {"type": "lit", "value": "AAPL"},
            },
            "post_where": {
                "type": "gt",
                "left": {"type": "col", "name": "score"},
                "right": {"type": "lit", "value": 0},
            },
            "order_by": [{"field": "score", "direction": "desc"}],
            "limit_per_day": 20,
        },
    }


class _FakeResult:
    column_names = ["ticker", "date", "close", "above_50", "score", "screen_count", "mean_price"]
    result_rows = [("AAPL", date(2024, 12, 31), 100.0, 1, 2.0, 1, 101.0)]


class _FakeClient:
    def __init__(self) -> None:
        self.sql = ""
        self.parameters = {}

    def query(self, sql: str, parameters: dict) -> _FakeResult:
        self.sql = sql
        self.parameters = parameters
        return _FakeResult()


def test_universe_adapter_compiles_full_bounded_expression_surface() -> None:
    from sigmarail.universe import universe_run

    client = _FakeClient()
    result = universe_run(_request(), client=client)

    assert "error" not in result, result
    assert result["registry_digest"].startswith("sha256:")
    assert result["computed_aliases"] == ["above_50", "score", "screen_count", "mean_price"]
    assert result["required_fields"] == ["ticker", "date", "close", "above_50", "score", "screen_count", "mean_price"]
    assert result["rows"][0]["date"] == "2024-12-31"
    assert "toUInt8(ifNull(" in client.sql
    assert "isNotNull(d0.`close`)" in client.sql
    assert "arrayAvg([" not in client.sql
    assert "SELECT * FROM (" in client.sql
    assert "LIMIT 20 BY `date` LIMIT 300000" in client.sql
    assert "AAPL" not in client.sql
    assert "AAPL" in client.parameters.values()


def test_universe_adapter_auto_resolves_only_declared_core_joins() -> None:
    from sigmarail.universe import _adapt_universe_request

    request = _request()
    request["spec"]["select"].append("mrt_roe")
    query, _ = _adapt_universe_request(request)

    assert len(query.joins) == 1
    assert "screener_fundamentals_daily" in query.joins[0].relationship_id


def test_universe_membership_aggregate_compiles_without_detail_limits() -> None:
    from sigmarail.universe import universe_membership_counts

    class AggregateClient:
        sql = ""
        parameters = {}

        def query(self, sql: str, parameters: dict) -> _FakeResult:
            self.sql = sql
            self.parameters = parameters
            result = _FakeResult()
            result.column_names = ["day", "member_count"]
            result.result_rows = [(date(2024, 12, 31), 1)]
            return result

    client = AggregateClient()
    result = universe_membership_counts(
        _request()["spec"],
        start_date="2024-12-01",
        end_date="2024-12-31",
        client=client,
    )

    assert result == [{"date": "2024-12-31", "count": 1}]
    assert "GROUP BY q.`date`" in client.sql
    assert "LIMIT" not in client.sql.upper()
    assert client.parameters["start_date"] == "2024-12-01"
    assert client.parameters["end_date"] == "2024-12-31"


def test_universe_measure_series_compiles_registered_computed_aliases() -> None:
    from sigmarail.universe import universe_measure_series

    class MeasureClient:
        sql = ""
        parameters = {}

        def query(self, sql: str, parameters: dict) -> _FakeResult:
            self.sql = sql
            self.parameters = parameters
            result = _FakeResult()
            result.column_names = ["day", "score", "above_50"]
            result.result_rows = [(date(2024, 12, 31), 2.0, 1.0)]
            return result

    client = MeasureClient()
    result = universe_measure_series(
        _request()["spec"],
        aliases=["score", "above_50"],
        start_date="2024-12-01",
        end_date="2024-12-31",
        client=client,
    )

    assert result == {"score": [2.0], "above_50": [1.0]}
    assert "GROUP BY u.`date`" in client.sql
    assert "AAPL" not in client.sql
    assert client.parameters["start_date"] == "2024-12-01"
    assert client.parameters["end_date"] == "2024-12-31"


def test_universe_measure_series_rejects_unregistered_alias() -> None:
    from sigmarail.universe import UniverseRequestError, universe_measure_series

    with pytest.raises(UniverseRequestError, match="declared in spec.computed"):
        universe_measure_series(
            _request()["spec"],
            aliases=["arbitrary_sql"],
            start_date="2024-12-01",
            end_date="2024-12-31",
            client=_FakeClient(),
        )


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda body: body["spec"].update(where_sql="close > 0"), "where_sql is unsupported"),
        (lambda body: body["spec"].update(spine="ext_analyst_estimates_screener_estimates_daily"), "supports screener_price_tech_daily"),
        (lambda body: body["spec"].update(select=["not_a_core_field"]), "not registered"),
        (lambda body: body["spec"].update(limit_per_day=5001), "between 1 and 5000"),
    ],
)
def test_universe_adapter_rejects_unsupported_inputs(mutate, message: str) -> None:
    from sigmarail.universe import UniverseRequestError, _adapt_universe_request

    request = _request()
    mutate(request)
    with pytest.raises((UniverseRequestError, ValueError), match=message):
        _adapt_universe_request(request)


def test_lean_compatibility_routes_publish_registry_and_reject_unsafe_sql(monkeypatch) -> None:
    from django.test import Client
    from sigmarail import universe as universe_module

    client = Client()
    monkeypatch.setenv("SIGMARAIL_API_KEY", "test-secret")
    assert client.get("/v1/meta").status_code == 401
    assert client.get("/v1/meta", HTTP_X_API_KEY="test-secret").status_code == 200
    monkeypatch.delenv("SIGMARAIL_API_KEY")
    meta = client.get("/v1/meta")
    sources = client.get("/v1/schema/sources")
    source_fields = client.get("/v1/schema/sources/px/fields")
    unsafe = _request()
    unsafe["spec"]["where_sql"] = "close > 0"

    assert meta.status_code == 200
    assert meta.json()["dialect"]["id"] == "C-SIGMARAIL-EXPR-V1"
    assert meta.json()["registry_digest"].startswith("sha256:")
    assert sources.status_code == 200
    assert {row["prefix"] for row in sources.json()["sources"]} >= {"px", "fd", "rt", "st", "ow"}
    assert source_fields.status_code == 200
    assert source_fields.json()["field_count"] > 0
    monkeypatch.setattr(
        universe_module,
        "query_dataset",
        lambda query, client=None, **kwargs: {
            "row_count": 1,
            "rows": [{"ticker": "AAPL", "date": "2024-12-31"}],
            "columns": ["ticker", "date"],
        },
    )
    successful = client.post("/v1/universe/run", _request(), content_type="application/json")
    rejected = client.post("/v1/universe/run", unsafe, content_type="application/json")
    assert successful.status_code == 200
    assert successful.json()["rows"][0]["ticker"] == "AAPL"
    assert rejected.status_code == 400
    assert "where_sql is unsupported" in rejected.json()["error"]


def test_lean_api_accepts_docker_host_header() -> None:
    """Containers reach a host-run local Studio API as host.docker.internal."""
    from django.test import Client

    response = Client(HTTP_HOST="host.docker.internal").get("/v1/meta")

    assert response.status_code == 200
    assert response.json()["dialect"]["id"] == "C-SIGMARAIL-EXPR-V1"


@pytest.mark.integration
def test_lean_universe_reads_synthetic_rows_and_computed_values(global_client) -> None:
    from sigmarail.universe import universe_run

    request = _request()
    result = universe_run(request, client=global_client)

    assert "error" not in result, result
    assert result["row_count"] == 1
    assert result["rows"][0]["ticker"] == "AAPL"
    assert result["rows"][0]["above_50"] == 1
    assert result["rows"][0]["score"] == pytest.approx(result["rows"][0]["close"] / 50)


@pytest.mark.integration
def test_universe_session_dates_are_distinct_and_newest_first(global_client) -> None:
    """One entry per session; the screener repeats each date once per ticker (#37)."""
    from sigmarail.universe import universe_session_dates

    dates = universe_session_dates(through="2024-12-31", limit=30, client=global_client)

    assert len(dates) == 30
    assert len(set(dates)) == len(dates)
    assert dates == sorted(dates, reverse=True)
    assert dates[0] <= "2024-12-31"


@pytest.mark.integration
def test_universe_membership_by_ticker_runs_on_clickhouse(global_client) -> None:
    """Tenure binds its ticker list in the compiler's client-side style (Days in universe, #37)."""
    from sigmarail.universe import universe_membership_by_ticker

    sessions = global_client.query(
        "SELECT count() FROM screener_price_tech_daily FINAL "
        "WHERE ticker = 'AAPL' AND date BETWEEN '2024-12-02' AND '2024-12-31' AND close > 0"
    ).result_rows[0][0]
    tenure = universe_membership_by_ticker(
        _request()["spec"],
        start_date="2024-12-02",
        end_date="2024-12-31",
        tickers=["AAPL", "MSFT"],
        client=global_client,
    )

    assert sessions > 0
    assert tenure == {"AAPL": sessions}


@pytest.mark.integration
def test_universe_membership_samples_runs_on_clickhouse(global_client) -> None:
    from sigmarail.universe import universe_membership_samples

    samples = universe_membership_samples(
        _request()["spec"],
        start_date="2024-12-02",
        end_date="2024-12-31",
        sample_dates=["2024-12-31"],
        client=global_client,
    )

    assert samples == [{"date": "2024-12-31", "ticker": "AAPL"}]


@pytest.mark.integration
def test_screener_security_type_maps_synthetic_categories(global_client) -> None:
    rows = global_client.query(
        "SELECT DISTINCT category, security_type FROM screener_price_tech_daily FINAL ORDER BY category"
    ).result_rows
    mapping = dict(rows)

    assert mapping["Domestic Common Stock"] == "common_stock"
    assert mapping["Domestic Common Stock Primary Class"] == "common_stock"
    assert mapping["ETF"] == "etf"
    assert mapping["IDX"] == "index"
    assert set(mapping.values()) <= {
        "common_stock", "adr", "etf", "etn", "cef", "index", "preferred", "warrant", "unit", "other", "unknown",
    }


@pytest.mark.integration
def test_screener_closeunadj_is_the_unadjusted_close(global_client) -> None:
    """The screener carries Sharadar closeunadj (as traded) under its source name."""
    total, matched = global_client.query(
        """
        SELECT
            count(),
            countIf(s.closeunadj IS NOT NULL AND s.closeunadj = p.closeunadj)
        FROM screener_price_tech_daily AS s FINAL
        INNER JOIN daily_prices AS p FINAL ON s.ticker = p.ticker AND s.date = p.date
        WHERE p.closeunadj IS NOT NULL
        """
    ).result_rows[0]

    assert total > 0
    assert matched == total


@pytest.mark.integration
def test_screener_marketcap_is_sharadar_daily_marketcap(global_client) -> None:
    total, matched, missing_as_zero = global_client.query(
        """
        SELECT
            count(),
            countIf(s.marketcap = d.marketcap),
            (SELECT countIf(marketcap = 0) FROM screener_price_tech_daily FINAL)
        FROM screener_price_tech_daily AS s FINAL
        INNER JOIN daily AS d FINAL ON s.ticker = d.ticker AND s.date = d.date
        """
    ).result_rows[0]

    assert total > 0
    assert matched == total
    assert missing_as_zero == 0, "a missing DAILY row must be NULL, not 0"


@pytest.mark.integration
def test_screener_adv20_dollar_is_the_20_session_dollar_volume(global_client) -> None:
    rows = global_client.query(
        """
        SELECT s.adv20_dollar, w.expected
        FROM screener_price_tech_daily AS s FINAL
        INNER JOIN (
            SELECT ticker, date,
                   avg(`close` * volume) OVER (
                       PARTITION BY ticker ORDER BY date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW
                   ) AS expected
            FROM daily_metrics FINAL
        ) AS w ON s.ticker = w.ticker AND s.date = w.date
        WHERE w.expected IS NOT NULL
        """
    ).result_rows

    assert rows
    assert all(got is not None and got == pytest.approx(want, rel=1e-9) for got, want in rows)


@pytest.mark.integration
def test_universe_filters_on_security_type(global_client) -> None:
    from sigmarail.universe import universe_run

    request = _request()
    request["spec"]["where"] = {
        "type": "any",
        "items": [
            {"type": "eq", "left": {"type": "col", "name": "security_type"}, "right": {"type": "lit", "value": value}}
            for value in ("common_stock", "adr")
        ],
    }
    request["spec"]["select"] = ["ticker", "date", "close", "security_type"]
    request["spec"]["computed"] = []
    request["spec"].pop("post_where")
    request["spec"]["order_by"] = [{"field": "ticker", "direction": "asc"}]
    result = universe_run(request, client=global_client)

    assert "error" not in result, result
    assert result["row_count"] > 0
    assert {row["security_type"] for row in result["rows"]} <= {"common_stock", "adr"}
    assert not {"SPY", "QQQ"} & {row["ticker"] for row in result["rows"]}


def test_universe_sector_summary_aggregates_all_members_without_limits() -> None:
    from sigmarail.universe import universe_sector_summary

    class SummaryClient:
        sql = ""
        parameters = {}

        def query(self, sql: str, parameters: dict) -> _FakeResult:
            self.sql = sql
            self.parameters = parameters
            result = _FakeResult()
            result.column_names = [
                "sector", "is_total", "member_count",
                "rs_rating_mean", "rs_rating_q", "rs_rating_n",
                "overall_score_mean", "overall_score_q", "overall_score_n",
                "atr_14_pct_mean", "atr_14_pct_q", "atr_14_pct_n",
            ]
            result.result_rows = [
                ("", 1, 12739, 55.0, [30.0, 55.0, 80.0], 6990, 5.0, [3.0, 5.0, 7.0], 7000, 3.2, [2.0, 3.0, 4.0], 7000),
                ("Technology", 0, 7000, 60.0, [40.0, 61.0, 80.0], 6990, 5.0, [3.0, 5.0, 7.0], 7000, 3.2, [2.0, 3.0, 4.0], 7000),
                ("Unknown / unclassified", 0, 5739, 0.0, [], 0, 0.0, [], 0, 0.0, [], 0),
            ]
            return result

    client = SummaryClient()
    result = universe_sector_summary(_request()["spec"], as_of="2024-12-31", client=client)

    assert result["count"] == 12739
    assert result["as_of"] == "2024-12-31"
    tech, unknown = result["sectors"]
    assert tech == {
        "sector": "Technology",
        "count": 7000,
        "rs_rating": {"count": 6990, "mean": 60.0, "q1": 40.0, "median": 61.0, "q3": 80.0},
        "overall_score": {"count": 7000, "mean": 5.0, "q1": 3.0, "median": 5.0, "q3": 7.0},
        "atr_14_pct": {"count": 7000, "mean": 3.2, "q1": 2.0, "median": 3.0, "q3": 4.0},
    }
    assert result["universe"]["rs_rating"]["median"] == 55.0
    assert unknown["rs_rating"] is None
    assert "GROUP BY ROLLUP(sector)" in client.sql
    assert "LIMIT" not in client.sql.upper()
    assert "quantilesExactIf(0.25, 0.5, 0.75)" in client.sql
    assert client.parameters["start_date"] == "2024-12-31"
    assert client.parameters["end_date"] == "2024-12-31"


@pytest.mark.parametrize("offset", [-1, 1, False])
def test_universe_adapter_rejects_field_offsets_and_points_to_lag(offset: int) -> None:
    from sigmarail.universe import UniverseRequestError, _adapt_universe_request

    request = _request()
    request["spec"]["where"]["left"] = {"type": "col", "name": "close", "offset": offset}
    request["spec"]["where"]["right"] = {"type": "lit", "value": 50}
    with pytest.raises((UniverseRequestError, ValueError), match=r"offsets were removed; use lag\(field, n\)"):
        _adapt_universe_request(request)


def test_universe_adapter_reads_a_stored_zero_offset_as_the_plain_field() -> None:
    from sigmarail.universe import universe_run

    request = _request()
    request["spec"]["computed"][0]["where"]["left"]["offset"] = 0
    with_zero = _FakeClient()
    plain = _FakeClient()
    assert "error" not in universe_run(request, client=with_zero)
    assert "error" not in universe_run(_request(), client=plain)
    assert with_zero.sql == plain.sql
