"""Heavy screen queries stop at a time limit and say so clearly (#420)."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from clickhouse_connect.driver.exceptions import DatabaseError, OperationalError, ProgrammingError
from django.test import override_settings
from graphql_relay import to_global_id
from rest_framework.test import APIClient

from apps.sigmarail_bridge.core_data import (
    QueryTimeLimitExceeded,
    _clickhouse_client,
    _screen_query_client_factory,
    is_query_time_limit_error,
)

pytestmark = pytest.mark.django_db

CLICKHOUSE = {
    "SIGMARAIL_CLICKHOUSE_ENABLED": True,
    "SIGMARAIL_CLICKHOUSE_HOST": "clickhouse.internal",
    "SIGMARAIL_CLICKHOUSE_USER": "studio_reader",
}

# The error ClickHouse returns when max_execution_time stops a query.
TIMEOUT = DatabaseError(
    "Received ClickHouse exception, code: 159, server response: Code: 159. DB::Exception: "
    "Timeout exceeded: elapsed 7001.2 ms, maximum: 7000 ms. (TIMEOUT_EXCEEDED)"
)


def _post(user, tenant, tenant_membership_factory, path, body):
    tenant_membership_factory(user=user, tenant=tenant)
    client = APIClient()
    client.force_authenticate(user=user)
    return client.post(path, body, format="json", HTTP_X_TENANT_ID=to_global_id("TenantType", tenant.id))


def _assert_time_limit_error(response, seconds):
    assert response.status_code == 503, response.json()
    body = response.json()
    assert body["code"] == "query_time_limit"
    assert body["time_limit_seconds"] == seconds
    assert f"{seconds}-second limit" in body["detail"]


def test_limited_client_asks_clickhouse_to_stop_the_query():
    with (
        override_settings(**CLICKHOUSE),
        patch("apps.sigmarail_bridge.core_data.clickhouse_connect.get_client", return_value=object()) as create,
    ):
        _clickhouse_client(time_limit=7)

    kwargs = create.call_args.kwargs
    assert kwargs["settings"] == {"max_execution_time": 7, "timeout_overflow_mode": "throw"}
    # The socket outlasts the server limit so ClickHouse's own error arrives first.
    assert kwargs["send_receive_timeout"] == 12


def test_limited_client_falls_back_when_the_reader_may_not_change_settings():
    unlimited = SimpleNamespace()
    with (
        override_settings(**CLICKHOUSE),
        patch(
            "apps.sigmarail_bridge.core_data.clickhouse_connect.get_client",
            side_effect=[ProgrammingError("Setting max_execution_time is readonly"), unlimited],
        ) as create,
    ):
        assert _clickhouse_client(time_limit=7) is unlimited

    assert "settings" not in create.call_args.kwargs
    # Later queries do not ask again for a setting the reader refused.
    assert unlimited.sigmarail_settings_refused is True


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TIMEOUT, True),
        (RuntimeError("universe query failed"), False),
        (DatabaseError("Code: 60. DB::Exception: Unknown table (UNKNOWN_TABLE)"), False),
        (OperationalError("HTTPConnectionPool(host='ch', port=8123): Read timed out. (read timeout=12)"), True),
        (OperationalError("Failed to establish a new connection: Connection refused"), False),
        (DatabaseError("Code: 1590. DB::Exception: something else"), False),
        (QueryTimeLimitExceeded("ran out"), True),
    ],
)
def test_time_limit_errors_are_recognised(exc, expected):
    assert is_query_time_limit_error(exc) is expected


def test_time_limit_error_is_recognised_through_a_wrapper():
    try:
        try:
            raise TIMEOUT
        except DatabaseError as inner:
            raise RuntimeError("sector counts failed") from inner
    except RuntimeError as outer:
        assert is_query_time_limit_error(outer)


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_preview_past_the_time_limit_returns_a_clear_error(user, tenant, tenant_membership_factory):
    native_client = SimpleNamespace(query=Mock(side_effect=TIMEOUT))
    with (
        patch(
            "apps.sigmarail_bridge.core_data.compile_universe_spec",
            return_value=("SELECT native preview", {"start_date": "2024-12-31", "end_date": "2024-12-31"}),
        ),
        patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=native_client) as create,
    ):
        response = _post(user, tenant, tenant_membership_factory, "/api/screens/preview-ir",
                         {"as_of": "2024-12-31", "spec": {"version": 1, "select": ["ticker"]}})

    _assert_time_limit_error(response, 7)
    assert create.call_args.kwargs == {"time_limit": 7}


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_preview_keeps_its_rows_when_only_the_tenure_query_hits_the_limit(user, tenant, tenant_membership_factory):
    query_result = SimpleNamespace(
        column_names=["ticker", "date", "close", "exchange"],
        result_rows=[["abc", date(2024, 12, 31), Decimal("12.5"), "NASDAQ"]],
    )
    with (
        patch(
            "apps.sigmarail_bridge.core_data.compile_universe_spec",
            return_value=("SELECT native preview", {"start_date": "2024-12-31", "end_date": "2024-12-31"}),
        ),
        patch("apps.sigmarail_bridge.core_data._clickhouse_client",
              return_value=SimpleNamespace(query=Mock(return_value=query_result))),
        patch("apps.sigmarail_bridge.core_data.universe_membership_by_ticker", side_effect=TIMEOUT),
    ):
        response = _post(user, tenant, tenant_membership_factory, "/api/screens/preview-ir",
                         {"as_of": "2024-12-31", "spec": {"version": 1, "select": ["ticker"]}, "include_tenure": True})

    assert response.status_code == 200
    body = response.json()
    assert body["tenure_error"] == "tenure_query_time_limit"
    assert body["rows"][0]["ticker"] == "ABC"
    assert body["rows"][0]["days_in_universe"] is None


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_sector_range_past_the_time_limit_returns_a_clear_error(user, tenant, tenant_membership_factory):
    with (
        patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=object()) as create,
        patch("apps.sigmarail_bridge.core_data.universe_membership_sector_counts", side_effect=TIMEOUT),
    ):
        response = _post(user, tenant, tenant_membership_factory, "/api/screens/universe-sector-range",
                         {"spec": {"version": 1}, "start_date": "2010-01-01", "end_date": "2026-12-04"})

    _assert_time_limit_error(response, 7)
    assert create.call_args.kwargs == {"time_limit": 7}


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_sector_range_other_failures_stay_502(user, tenant, tenant_membership_factory):
    with (
        patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=object()),
        patch("apps.sigmarail_bridge.core_data.universe_membership_sector_counts",
              side_effect=RuntimeError("connection refused")),
    ):
        response = _post(user, tenant, tenant_membership_factory, "/api/screens/universe-sector-range",
                         {"spec": {"version": 1}, "start_date": "2010-01-01", "end_date": "2026-12-04"})

    assert response.status_code == 502


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_sector_summary_past_the_time_limit_returns_a_clear_error(user, tenant, tenant_membership_factory):
    with (
        patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=Mock()),
        patch("apps.sigmarail_bridge.core_data.universe_sector_summary", side_effect=TIMEOUT),
    ):
        response = _post(user, tenant, tenant_membership_factory, "/api/screens/universe-sector-summary",
                         {"spec": {"version": 1}, "as_of": "2026-12-04"})

    _assert_time_limit_error(response, 7)


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_sparklines_past_the_time_limit_return_a_clear_error(user, tenant, tenant_membership_factory):
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client",
               return_value=SimpleNamespace(query=Mock(side_effect=TIMEOUT))) as create:
        response = _post(user, tenant, tenant_membership_factory, "/api/screens/sparklines",
                         {"tickers": ["SPY"], "as_of": "2026-12-04"})

    _assert_time_limit_error(response, 7)
    assert create.call_args.kwargs == {"time_limit": 7}


class _RecordingClient:
    """Stands in for a clickhouse_connect client: records settings and queries."""

    def __init__(self, *, time_limit=None):
        self.time_limit = time_limit
        self.settings = {}
        self.queries = []

    def set_client_setting(self, key, value):
        self.settings[key] = value

    def query(self, sql, parameters=None):
        self.queries.append((sql, dict(self.settings)))
        return SimpleNamespace(result_rows=[])

    def close(self):
        pass


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=25)
def test_clients_of_one_request_share_its_deadline():
    clock = [1000.0]
    with (
        patch("apps.sigmarail_bridge.core_data._clickhouse_client", _RecordingClient),
        patch("apps.sigmarail_bridge.core_data.time.monotonic", lambda: clock[0]),
    ):
        factory = _screen_query_client_factory()
        first, second = factory(), factory()
        first.query("SELECT 1")
        clock[0] += 20.5
        second.query("SELECT 2")
        clock[0] += 5
        # The request's 25 s are spent: the next query never reaches ClickHouse.
        with pytest.raises(QueryTimeLimitExceeded) as raised:
            first.query("SELECT 3")

    assert first.time_limit == 25
    # Each query may run only for the seconds the request has left.
    assert first.queries == [("SELECT 1", {"max_execution_time": 25})]
    assert second.queries == [("SELECT 2", {"max_execution_time": 5})]
    assert is_query_time_limit_error(raised.value)


def test_a_reader_that_refused_settings_is_not_asked_again():
    client = _RecordingClient()
    client.sigmarail_settings_refused = True
    with patch("apps.sigmarail_bridge.core_data._clickhouse_client", return_value=client):
        _screen_query_client_factory()().query("SELECT 1")
    assert client.queries == [("SELECT 1", {})]


@override_settings(**CLICKHOUSE, SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS=7)
def test_universe_history_across_threads_stops_at_the_request_deadline(user, tenant, tenant_membership_factory):
    """The real universe_history: one query per session over several threads, one deadline."""
    from apps.sigmarail_bridge.tests.v3_examples import example

    clock = [1000.0]
    queries = []

    class _SlowClient(_RecordingClient):
        def query(self, sql, parameters=None):
            queries.append(sql)
            clock[0] += 3  # every query takes 3 s
            loaded = sql.startswith("SELECT DISTINCT date FROM ")  # the days a table has: every session (#1682)
            return SimpleNamespace(result_rows=[(date.fromisoformat(d),) for d in sessions] if loaded else [],
                                   column_names=[])

    sessions = [f"2026-01-{day:02d}" for day in range(1, 31)]
    with (
        patch("apps.sigmarail_bridge.core_data._clickhouse_client", _SlowClient),
        patch("apps.sigmarail_bridge.core_data.time.monotonic", lambda: clock[0]),
        patch("sigmarail.universe_v3_results.sessions_between", return_value=sessions),
        patch("sigmarail.universe_v3_results.sector_counts",
              side_effect=lambda q, d, p, client: client.query(f"SELECT {d}") and []),
    ):
        response = _post(user, tenant, tenant_membership_factory, "/api/strategy/v3/universe/history",
                         {"document": example("spy-buy-and-hold"), "start_date": "2026-01-01",
                          "end_date": "2026-01-30", "max_points": 30})

    _assert_time_limit_error(response, 7)
    # 7 s at 3 s a query: a few queries start, not all 30 sessions.
    assert len(queries) < 10


def test_a_client_with_a_memory_or_thread_limit_is_opened_with_every_limit_and_no_session_id():
    with (
        override_settings(**CLICKHOUSE),
        patch("apps.sigmarail_bridge.core_data.clickhouse_connect.get_client", return_value=object()) as create,
    ):
        _clickhouse_client(time_limit=10, max_memory=500_000_000, max_threads=2, autogenerate_session_id=False)

    kwargs = create.call_args.kwargs
    assert kwargs["settings"] == {
        "max_execution_time": 10,
        "timeout_overflow_mode": "throw",
        "max_memory_usage": 500_000_000,
        "max_threads": 2,
    }
    assert kwargs["send_receive_timeout"] == 15
    assert kwargs["autogenerate_session_id"] is False


@pytest.mark.parametrize("limit", [{"max_memory": 500_000_000}, {"max_threads": 2}])
def test_a_refused_memory_or_thread_limit_fails_instead_of_running_unlimited(limit):
    refused = ProgrammingError("Setting max_execution_time is readonly")
    with (
        override_settings(**CLICKHOUSE),
        patch("apps.sigmarail_bridge.core_data.clickhouse_connect.get_client", side_effect=refused) as create,
        pytest.raises(ProgrammingError) as raised,
    ):
        _clickhouse_client(time_limit=10, **limit)

    assert raised.value is refused
    assert create.call_count == 1
