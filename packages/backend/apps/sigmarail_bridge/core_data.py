"""Authenticated AppTension endpoints for SigmaRail's schema-bound core query API."""

from __future__ import annotations

import json
import logging
import math
import re
import time
from importlib.resources import files
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import clickhouse_connect
from django.conf import settings
from django.utils import timezone
from pydantic import ValidationError
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sigmarail.query import compile_query, describe_dataset, list_datasets, query_dataset
from sigmarail.universe import (
    compile_universe_spec,
    universe_membership_by_ticker,
    universe_membership_sector_counts,
    universe_sector_summary,
    universe_session_dates,
)
from sigmarail_spec.data_query import DataQueryV1

from .views import DomainAPIRouteView, _workspace_for_request

logger = logging.getLogger(__name__)


def _use_domain_api_when_native_data_is_disabled(request: Request):
    if settings.SIGMARAIL_CLICKHOUSE_ENABLED:
        return None
    return DomainAPIRouteView()._dispatch(request)


def _clickhouse_client(
    *,
    time_limit: int | None = None,
    max_memory: int | None = None,
    max_threads: int | None = None,
    autogenerate_session_id: bool | None = None,
):
    """A ClickHouse client; with ``time_limit``, every query stops after that many seconds.

    ClickHouse itself stops a limited query (``max_execution_time``), so a
    heavy screen neither holds a request open past the frontend proxy's
    timeout nor keeps running on the warehouse after the caller has gone (#420).

    ``max_memory`` (bytes) and ``max_threads`` limit each query too. A caller that
    gives either never gets an unlimited client: an account that may not set a limit
    raises ``ProgrammingError``. ``autogenerate_session_id=False`` opens a client
    that can run several queries at once.
    """
    if not settings.SIGMARAIL_CLICKHOUSE_ENABLED:
        raise RuntimeError("The direct SigmaRail ClickHouse query path is disabled.")
    if not settings.SIGMARAIL_CLICKHOUSE_HOST or not settings.SIGMARAIL_CLICKHOUSE_USER:
        raise RuntimeError("SigmaRail ClickHouse host and read-only user must be configured.")

    connection = {
        "host": settings.SIGMARAIL_CLICKHOUSE_HOST,
        "port": settings.SIGMARAIL_CLICKHOUSE_HTTP_PORT,
        "username": settings.SIGMARAIL_CLICKHOUSE_USER,
        "password": settings.SIGMARAIL_CLICKHOUSE_PASSWORD,
        "database": settings.SIGMARAIL_CLICKHOUSE_DATABASE,
        "secure": settings.SIGMARAIL_CLICKHOUSE_SECURE,
        "connect_timeout": 10,
    }
    if autogenerate_session_id is not None:
        connection["autogenerate_session_id"] = autogenerate_session_id
    limits = {}
    if time_limit is not None:
        limits |= {"max_execution_time": time_limit, "timeout_overflow_mode": "throw"}
    if max_memory is not None:
        limits["max_memory_usage"] = max_memory
    if max_threads is not None:
        limits["max_threads"] = max_threads
    if limits:
        from clickhouse_connect.driver.exceptions import ProgrammingError

        try:
            return clickhouse_connect.get_client(
                **connection,
                # The socket waits a little longer than the server-side limit
                # so the server's own TIMEOUT_EXCEEDED error arrives first.
                send_receive_timeout=30 if time_limit is None else time_limit + 5,
                settings=limits,
            )
        except ProgrammingError:
            if max_memory is not None or max_threads is not None:
                raise
            # A strictly read-only reader (readonly=1) may not change settings.
            # Serve the query unlimited rather than refuse it.
            logger.warning("ClickHouse reader may not set max_execution_time; screen queries run without a time limit")
            client = clickhouse_connect.get_client(**connection, send_receive_timeout=30)
            client.sigmarail_settings_refused = True
            return client
    return clickhouse_connect.get_client(**connection, send_receive_timeout=30)


def screen_query_time_limit() -> int:
    return max(1, int(settings.SIGMARAIL_SCREEN_QUERY_TIME_LIMIT_SECONDS))


class QueryTimeLimitExceeded(RuntimeError):
    """A request's screen time limit ran out before its next query could start."""


class _DeadlineClient:
    """A ClickHouse client whose queries share one request deadline (#420).

    Before each query, ``max_execution_time`` is set to the seconds the request
    has left, so a view that runs many queries (the v3 universe history runs
    one per session, over several threads) still stops at the limit. Once the
    deadline has passed, a query fails at once without reaching ClickHouse.
    """

    _QUERY_METHODS = ("query", "command", "raw_query", "raw_stream")

    def __init__(self, client, deadline: float):
        self._client = client
        self._deadline = deadline

    def __getattr__(self, name):
        attribute = getattr(self._client, name)
        if not callable(attribute) or not name.startswith(self._QUERY_METHODS):
            return attribute

        def limited(*args, **kwargs):
            remaining = math.ceil(self._deadline - time.monotonic())
            if remaining <= 0:
                raise QueryTimeLimitExceeded("the screen time limit ran out before this query started")
            setter = getattr(self._client, "set_client_setting", None)
            if setter is not None and not getattr(self._client, "sigmarail_settings_refused", False):
                setter("max_execution_time", remaining)
            return attribute(*args, **kwargs)

        return limited


def _screen_query_client_factory():
    """Make clients for one request; every client it makes shares the request's deadline."""
    limit = screen_query_time_limit()
    deadline = time.monotonic() + limit

    def factory():
        return _DeadlineClient(_clickhouse_client(time_limit=limit), deadline)

    return factory


def _screen_query_client():
    """The client heavy screen views use: its queries together stop at the screen time limit."""
    return _screen_query_client_factory()()


_CLICKHOUSE_TIMEOUT_EXCEEDED = "TIMEOUT_EXCEEDED"
_CLICKHOUSE_TIMEOUT_CODE = re.compile(r"\bcode:\s*159\b", re.IGNORECASE)


def is_query_time_limit_error(exc: BaseException | None) -> bool:
    """True when ``exc`` (or anything it wraps) is a ClickHouse query timeout."""
    from clickhouse_connect.driver.exceptions import DatabaseError, OperationalError

    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        message = str(exc)
        if isinstance(exc, QueryTimeLimitExceeded):
            return True
        if isinstance(exc, DatabaseError) and (
            _CLICKHOUSE_TIMEOUT_CODE.search(message) or _CLICKHOUSE_TIMEOUT_EXCEEDED in message
        ):
            return True
        if isinstance(exc, OperationalError) and "read timed out" in message.lower():
            return True
        exc = exc.__cause__ or exc.__context__
    return False


_CLICKHOUSE_MEMORY_LIMIT = "MEMORY_LIMIT_EXCEEDED"
_CLICKHOUSE_MEMORY_CODE = re.compile(r"\bcode:\s*241\b", re.IGNORECASE)


def screen_query_max_memory() -> int:
    """Bytes of ClickHouse memory one statement of a range count may use (ADR 0114 rule 2)."""
    return max(1, int(settings.SIGMARAIL_SCREEN_QUERY_MAX_MEMORY_BYTES))


def is_query_memory_limit_error(exc: BaseException | None) -> bool:
    """True when ``exc`` (or anything it wraps) is ClickHouse's memory limit (code 241)."""
    from clickhouse_connect.driver.exceptions import DatabaseError

    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        message = str(exc)
        if isinstance(exc, DatabaseError) and (
            _CLICKHOUSE_MEMORY_CODE.search(message) or _CLICKHOUSE_MEMORY_LIMIT in message
        ):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def query_time_limit_response(what: str = "screen query") -> Response:
    """The clear error a heavy query returns when it runs past its time limit."""
    limit = screen_query_time_limit()
    return Response(
        {
            "detail": (
                f"This {what} ran past its {limit}-second limit and was stopped. "
                "Narrow the date range or add conditions, then try again."
            ),
            "code": "query_time_limit",
            "time_limit_seconds": limit,
        },
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


class CoreDatasetsView(APIView):
    """List SQL-generated core datasets without querying ClickHouse."""

    def get(self, request: Request) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error
        return Response(list_datasets())


class CoreDatasetView(APIView):
    """Return the SQL-generated field and lineage contract for a core dataset."""

    def get(self, request: Request, dataset_id: str) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error
        try:
            return Response(describe_dataset(dataset_id))
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_404_NOT_FOUND)


class CoreQueryView(APIView):
    """Validate a SigmaRail query contract and execute it using a read-only client."""

    def post(self, request: Request) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error

        body: dict[str, Any] = request.data if isinstance(request.data, dict) else {}
        try:
            query = DataQueryV1.model_validate(body)
            compile_query(query)
        except (ValidationError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            client = _clickhouse_client()
        except Exception:
            return Response(
                {"detail": "SigmaRail ClickHouse query service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        result = query_dataset(query, client=client)
        if "error" in result:
            response_status = (
                status.HTTP_400_BAD_REQUEST if result.get("code") == "invalid_query" else status.HTTP_502_BAD_GATEWAY
            )
            return Response(result, status=response_status)
        return Response(result)


class LatestTradingDateView(APIView):
    """Return the latest available price date through SigmaRail's typed query API."""

    def get(self, request: Request) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error

        date_field = "sigmarail.field.screener_price_tech_daily.date.date"
        try:
            query = DataQueryV1.model_validate(
                {
                    "version": 1,
                    "module_id": "sigmarail.core",
                    "dataset_id": "sigmarail.core.screener_price_tech_daily",
                    "select": [{"field_id": date_field, "alias": "latest_date"}],
                    "where": {
                        "op": "lte",
                        "field_id": date_field,
                        "value": timezone.localdate().isoformat(),
                    },
                    "order_by": [{"field_id": date_field, "direction": "desc"}],
                    "limit": 1,
                }
            )
            compile_query(query)
        except (ValidationError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            client = _clickhouse_client()
        except Exception:
            return Response(
                {"detail": "SigmaRail ClickHouse query service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        result = query_dataset(query, client=client)
        if "error" in result:
            response_status = (
                status.HTTP_400_BAD_REQUEST if result.get("code") == "invalid_query" else status.HTTP_502_BAD_GATEWAY
            )
            return Response(result, status=response_status)

        rows = result.get("rows") or []
        latest = rows[0].get("latest_date") if rows else None
        return Response({"latest_date": latest})


class AsOfDateRangeView(APIView):
    """List distinct recent screener sessions (newest first) for the as-of scrubber."""

    def get(self, request: Request) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error

        try:
            limit = int(request.query_params.get("limit") or 10000)
        except (TypeError, ValueError):
            return Response({"detail": "limit must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        limit = min(max(limit, 1), 10000)

        try:
            client = _clickhouse_client()
        except Exception:
            return Response(
                {"detail": "SigmaRail ClickHouse query service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            dates = universe_session_dates(
                through=timezone.localdate().isoformat(), limit=limit, client=client, loaded_only=True,
            )
        except Exception:
            logger.exception("SigmaRail as-of session listing failed")
            return Response(
                {"detail": "SigmaRail ClickHouse query failed."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({"dates": dates, "count": len(dates)})


_MARKET_CONTEXT_COLUMNS = (
    "date",
    "weekly_allocation_fraction",
    "weekly_allocation_tier",
    "composite_score_normalized",
    "market_regime_signal",
    "is_bear_market_active",
    "allocation_note",
    "breadth_200d",
    "breadth_50d",
    "spy_close",
    "spy_sma200d",
    "spy_sma50d",
    "spy_above200d",
    "spy_above50d",
    "spy_below200d",
    "spy_below200d_3d",
    "ma50_gt_ma200",
    "ma50_slope_pos",
    "ma200_slope_pos",
    "ma_stack_score",
    "risk_on_fast_flags",
    "risk_off_fast_flags",
    "clamp_risk_off",
    "breadth_thrust",
    "ftd",
    "distribution_count_25d",
    "breadth55_days15",
    "is_bear_market_enhanced",
    "bear_severity",
    "bear_market_score",
    "pct_near_52w_high",
    "pct_near_52w_low",
    "pct_above_sma20d",
    "pct_above_sma50d",
    "pct_above_sma200d",
    "pct_above_sma20d_sma5",
    "pct_above_sma50d_sma5",
    "pct_above_sma200d_sma5",
    "price_vs_sma30w_pct",
    "price_vs_sma40w_pct",
    "sma30w_vs_sma40w_pct",
    "sma40w_slope_pct",
    "trend_score",
    "pct_sp500_above_sma40w",
    "pct_stocks_above_sma200",
    "market_sma200_trend_strength",
    "vix_close",
    "vix_sma20d",
    "vix_sma50d",
    "vix_sma200d",
    "vix_vs_sma20d_pct",
    "vix_vs_sma50d_pct",
    "vix_vs_sma200d_pct",
    "vix_contango_proxy",
    "vix_spike_flag",
    "vix_above_sma200d",
    "uvxy_vs_vix_basis",
    "svxy_vs_vix_basis",
)


class MarketContextView(APIView):
    """Read the historical core market-context series through typed dataset fields."""

    def get(self, request: Request) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error

        start_date = str(request.query_params.get("start_date") or "").strip()
        end_date = str(request.query_params.get("end_date") or "").strip()
        if not start_date or not end_date:
            return Response(
                {"detail": "start_date and end_date are required (YYYY-MM-DD)"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            start = date.fromisoformat(start_date)
            end = date.fromisoformat(end_date)
        except ValueError:
            return Response(
                {"detail": "start_date and end_date must be valid YYYY-MM-DD dates"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if start > end:
            return Response(
                {"detail": "start_date must be on or before end_date"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            limit = int(request.query_params.get("limit") or 2000)
        except (TypeError, ValueError):
            return Response({"detail": "limit must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        limit = min(max(limit, 1), 5000)

        date_field = "sigmarail.field.market_context_daily.date.date"
        try:
            query = DataQueryV1.model_validate(
                {
                    "version": 1,
                    "module_id": "sigmarail.core",
                    "dataset_id": "sigmarail.core.market_context_daily",
                    "select": [
                        {
                            "field_id": f"sigmarail.field.market_context_daily.{column}.{column}",
                            "alias": column,
                        }
                        for column in _MARKET_CONTEXT_COLUMNS
                    ],
                    # market_context_daily has no reviewed as-of declaration;
                    # filter its time field directly instead of using query-level
                    # as-of/date-range semantics reserved for reviewed datasets.
                    "where": {
                        "op": "all",
                        "items": [
                            {"op": "gte", "field_id": date_field, "value": start.isoformat()},
                            {"op": "lte", "field_id": date_field, "value": end.isoformat()},
                        ],
                    },
                    "order_by": [{"field_id": date_field, "direction": "asc"}],
                    # The typed query limit is capped at 1,000; the bounded
                    # total limit preserves the existing endpoint's 5,000 cap.
                    "limit": min(limit, 1000),
                }
            )
            compile_query(query, total_limit=limit)
        except (ValidationError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            client = _clickhouse_client()
        except Exception:
            return Response(
                {"detail": "SigmaRail ClickHouse query service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        result = query_dataset(query, client=client, total_limit=limit)
        if "error" in result:
            response_status = (
                status.HTTP_400_BAD_REQUEST if result.get("code") == "invalid_query" else status.HTTP_502_BAD_GATEWAY
            )
            return Response(result, status=response_status)
        rows = result.get("rows") or []
        return Response([{key: _preview_json_value(value) for key, value in row.items()} for row in rows])


class ScreenSparklinesView(APIView):
    """Return compact weekly close series for a bounded set of screener cards."""

    @staticmethod
    def _query_client():
        # During the AppTension cutover, the native data API is opt-in. The
        # existing Studio chart and overview endpoints still use the shared
        # SigmaRail database config, so keep this read-only batch endpoint on
        # that same client until the native query service is enabled locally.
        if settings.SIGMARAIL_CLICKHOUSE_ENABLED:
            return _screen_query_client()

        from screens.ch import get_ch_client

        return get_ch_client()

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error

        body: dict[str, Any] = request.data if isinstance(request.data, dict) else {}
        raw_tickers = body.get("tickers")
        if not isinstance(raw_tickers, list) or not raw_tickers:
            return Response({"detail": "tickers must be a non-empty array."}, status=status.HTTP_400_BAD_REQUEST)
        if len(raw_tickers) > 100:
            return Response({"detail": "At most 100 tickers may be requested."}, status=status.HTTP_400_BAD_REQUEST)

        tickers: list[str] = []
        for raw_ticker in raw_tickers:
            ticker = str(raw_ticker).strip().upper()
            if not ticker or len(ticker) > 16 or not all(ch.isalnum() or ch in ".-/" for ch in ticker):
                return Response({"detail": f"Invalid ticker: {raw_ticker!r}."}, status=status.HTTP_400_BAD_REQUEST)
            if ticker not in tickers:
                tickers.append(ticker)

        as_of_raw = str(body.get("as_of") or "").strip()
        try:
            as_of = date.fromisoformat(as_of_raw)
        except ValueError:
            return Response(
                {"detail": "as_of must be a valid date in YYYY-MM-DD format."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if as_of.isoformat() != as_of_raw:
            return Response(
                {"detail": "as_of must be a valid date in YYYY-MM-DD format."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        start = as_of - timedelta(days=364)

        query = """
            SELECT
                ticker,
                toStartOfWeek(date, 1) AS week_start,
                argMax(close, (date, lastupdated)) AS weekly_close
            FROM screener_price_tech_daily
            WHERE ticker IN %(tickers)s
              AND date >= toDate(%(start_date)s)
              AND date <= toDate(%(as_of)s)
              AND close IS NOT NULL
            GROUP BY ticker, week_start
            ORDER BY ticker ASC, week_start DESC
        """
        try:
            client = self._query_client()
            result = client.query(
                query,
                parameters={
                    "tickers": tuple(tickers),
                    "start_date": start.isoformat(),
                    "as_of": as_of.isoformat(),
                },
            )
        except Exception as exc:
            if is_query_time_limit_error(exc):
                return query_time_limit_response("chart query")
            logger.exception("Screener sparkline ClickHouse query failed")
            return Response(
                {"detail": "Batched screen chart data is unavailable."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # The inclusive 364-day range can cover 53 calendar week buckets. Keep
        # the latest 52 and return them oldest-first for a stable left-to-right plot.
        grouped: dict[str, list[dict[str, Any]]] = {ticker: [] for ticker in tickers}
        for symbol, week_start, close in result.result_rows:
            if close is None:
                continue
            grouped.setdefault(str(symbol).upper(), []).append(
                {"date": _preview_json_value(week_start), "close": _preview_json_value(close)}
            )
        series = {
            ticker: sorted(points, key=lambda point: point["date"])[-52:]
            for ticker, points in grouped.items()
        }
        return Response({"as_of": as_of.isoformat(), "weeks": 52, "series": series})


def _preview_json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        try:
            value = float(value)
        except (OverflowError, ValueError):
            return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if not isinstance(value, (str, int, float, bool, list, tuple, dict)):
        item = getattr(value, "item", None)
        if callable(item):
            return _preview_json_value(item())
        return str(value)
    return value


def _shape_universe_preview(rows: list[dict[str, Any]], as_of: str) -> list[dict[str, Any]]:
    shaped = []
    for source in rows:
        row = {
            "ticker": str(source.get("ticker") or "").upper(),
            "date": str(source.get("date") or as_of),
            "close": source.get("closeadj") if source.get("closeadj") is not None else source.get("close"),
            "rs_rating": source.get("rs_rating"),
            "technical_rating": source.get("technical_rating"),
            "setup_quality_rating": source.get("setup_quality_rating"),
            "high_growth_momentum_rating": source.get("high_growth_momentum_rating"),
            "avg_vol_50d": source.get("avg_vol_50d"),
            "overall_score": source.get("overall_score"),
            "minervini_score": source.get("minervini_score"),
            "oneil_score": source.get("oneil_score"),
            "classification": source.get("classification"),
            "industry_group_rank": source.get("industry_group_rank"),
        }
        core = set(row) | {"closeadj"}
        row.update({key: value for key, value in source.items() if key not in core})
        shaped.append({key: _preview_json_value(value) for key, value in row.items()})
    return shaped


class UniversePreviewView(APIView):
    """Execute compatible universe previews through SigmaRail Core in AppTension."""

    def post(self, request: Request) -> Response:
        fallback = _use_domain_api_when_native_data_is_disabled(request)
        if fallback is not None:
            return fallback
        _, error = _workspace_for_request(request)
        if error:
            return error

        body = request.data if isinstance(request.data, dict) else {}
        as_of = str(body.get("as_of") or "").strip()[:10]
        if not as_of:
            return Response({"detail": "as_of is required"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            as_of_date = date.fromisoformat(as_of)
        except ValueError:
            return Response({"detail": "as_of must be an ISO date"}, status=status.HTTP_400_BAD_REQUEST)
        spec = body.get("spec")
        if not isinstance(spec, dict):
            return Response({"detail": "spec must be an object"}, status=status.HTTP_400_BAD_REQUEST)

        # Request exchange with the preview so this route does not need a
        # second lookup. The compiler rejects fields outside its installed
        # contract; those specs continue through the compatibility service.
        native_spec = dict(spec)
        select = spec.get("select")
        if isinstance(select, list) and all(isinstance(item, str) for item in select):
            native_spec["select"] = list(dict.fromkeys([*select, "exchange"]))
        try:
            sql, params = compile_universe_spec(
                native_spec,
                start_date=as_of_date.isoformat(),
                end_date=as_of_date.isoformat(),
            )
        except (ValidationError, ValueError, TypeError):
            return DomainAPIRouteView()._dispatch(request)

        try:
            client = _screen_query_client()
        except Exception:
            return Response(
                {"detail": "SigmaRail ClickHouse query service is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        try:
            result = client.query(sql, parameters=params)
            result_date = as_of
            raw_rows = [
                {name: _preview_json_value(value) for name, value in zip(result.column_names, values, strict=True)}
                for values in result.result_rows
            ]

            # Fall back only when the requested session has no source data.
            # A valid session with zero matches is a real empty universe and
            # must not silently show membership from a prior date.
            if not raw_rows:
                session_data = client.query(
                    "SELECT 1 FROM screener_price_tech_daily WHERE date = {as_of:Date} LIMIT 1",
                    parameters={"as_of": as_of},
                )
                has_session_data = bool(getattr(session_data, "result_rows", []))
                if not has_session_data:
                    latest = client.query(
                        "SELECT max(date) FROM screener_price_tech_daily WHERE date < {as_of:Date}",
                        parameters={"as_of": as_of},
                    )
                    latest_rows = getattr(latest, "result_rows", [])
                    fallback_date = str(latest_rows[0][0])[:10] if latest_rows and latest_rows[0][0] else None
                    if fallback_date and fallback_date != as_of:
                        sql, params = compile_universe_spec(
                            native_spec,
                            start_date=fallback_date,
                            end_date=fallback_date,
                        )
                        result = client.query(sql, parameters=params)
                        result_date = fallback_date
                        raw_rows = [
                            {name: _preview_json_value(value) for name, value in zip(result.column_names, values, strict=True)}
                            for values in result.result_rows
                        ]
        except Exception as exc:
            if is_query_time_limit_error(exc):
                return query_time_limit_response()
            logger.exception("SigmaRail universe preview ClickHouse query failed")
            return Response(
                {"detail": "SigmaRail ClickHouse query failed."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        rows = _shape_universe_preview(raw_rows, result_date)
        tenure_error: str | None = None
        if body.get("include_tenure") and rows:
            tenure_start = str(body.get("tenure_start") or body.get("start_date") or "").strip()
            if not tenure_start:
                tenure_start = (date.fromisoformat(result_date) - timedelta(days=int(252 * 1.45))).isoformat()
            tickers = [row["ticker"] for row in rows if row.get("ticker")]
            try:
                tenure = universe_membership_by_ticker(
                    spec,
                    start_date=tenure_start,
                    end_date=result_date,
                    tickers=tickers or None,
                    client=client,
                )
                for row in rows:
                    row["days_in_universe"] = int(tenure.get(row["ticker"], 0))
            except Exception as exc:
                # Unknown is not zero: rows keep None, and the response says why.
                if is_query_time_limit_error(exc):
                    tenure_error = "tenure_query_time_limit"
                else:
                    logger.exception(
                        "SigmaRail universe tenure query failed (start %s, end %s)", tenure_start, result_date
                    )
                    tenure_error = "tenure_query_failed"
                for row in rows:
                    row["days_in_universe"] = None

        return Response(
            {
                "as_of": result_date,
                **({"as_of_requested": as_of, "as_of_fallback": result_date} if result_date != as_of else {}),
                **({"tenure_error": tenure_error} if tenure_error else {}),
                "count": len(rows),
                "rows": rows,
                "screen_ir": "universe_query_v1",
                "spec": spec,
                "sql": sql.strip(),
                "params": {key: params[key] for key in sorted(params)},
                "limit": int(spec.get("limit_per_day", 500)),
            }
        )


class UniverseSectorRangeView(APIView):
    """Aggregate complete strategy-universe membership by date and sector."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error

        body = request.data if isinstance(request.data, dict) else {}
        spec = body.get("spec")
        if not isinstance(spec, dict):
            return Response({"detail": "spec must be an object"}, status=status.HTTP_400_BAD_REQUEST)
        start_date = str(body.get("start_date") or "").strip()
        end_date = str(body.get("end_date") or "").strip()
        try:
            start = date.fromisoformat(start_date)
            end = date.fromisoformat(end_date)
        except ValueError:
            return Response(
                {"detail": "start_date and end_date must be valid YYYY-MM-DD dates"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if start > end:
            return Response(
                {"detail": "start_date must be on or before end_date"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            client = _screen_query_client()
            sector_counts = universe_membership_sector_counts(
                spec,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                client=client,
            )
        except (ValidationError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            if is_query_time_limit_error(exc):
                return query_time_limit_response()
            logger.exception("SigmaRail universe sector-range query failed")
            return Response(
                {"detail": "SigmaRail universe sector-range query is unavailable."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        totals: dict[str, int] = {}
        for row in sector_counts:
            day = str(row["date"])
            totals[day] = totals.get(day, 0) + int(row["count"])
        dates = sorted(totals)
        counts = [totals[day] for day in dates]
        return Response(
            {
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
                "dates": dates,
                "member_counts": counts,
                "sector_counts": sector_counts,
                "summary": {
                    "trading_days": len(dates),
                    "avg_members_per_day": round(sum(counts) / len(counts), 2) if counts else 0.0,
                    "min_members_per_day": min(counts) if counts else 0,
                    "max_members_per_day": max(counts) if counts else 0,
                },
            }
        )


class UniverseSectorSummaryView(APIView):
    """Summarize complete strategy-universe membership by sector on one date."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error

        body = request.data if isinstance(request.data, dict) else {}
        spec = body.get("spec")
        if not isinstance(spec, dict):
            return Response({"detail": "spec must be an object"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            as_of = date.fromisoformat(str(body.get("as_of") or "").strip())
        except ValueError:
            return Response({"detail": "as_of must be a valid YYYY-MM-DD date"}, status=status.HTTP_400_BAD_REQUEST)

        client = None
        try:
            client = _screen_query_client()
            summary = universe_sector_summary(spec, as_of=as_of.isoformat(), client=client)
        except (ValidationError, ValueError, TypeError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as exc:
            if is_query_time_limit_error(exc):
                return query_time_limit_response()
            logger.exception("SigmaRail universe sector-summary query failed")
            return Response(
                {"detail": "SigmaRail universe sector-summary query is unavailable."},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        finally:
            if client is not None:
                client.close()
        return Response(summary)


class UniverseCompileSqlView(APIView):
    """Compile the versioned universe spec without opening a ClickHouse connection."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error

        body: dict[str, Any] = request.data if isinstance(request.data, dict) else {}
        spec = body.get("spec")
        if not isinstance(spec, dict):
            return Response({"detail": "spec must be an object"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            sql, params = compile_universe_spec(spec)
        except Exception as exc:
            return Response(
                {"detail": f"failed to compile SigmaRail universe query: {exc}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response({"sql": sql.strip(), "params": {key: params[key] for key in sorted(params)}})


class UniverseSchemaView(APIView):
    """Serve the versioned universe-query schema packaged with SigmaRail Spec."""

    def get(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error

        path = files("sigmarail_spec").joinpath("data", "strategy", "universe-query.json")
        try:
            schema = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return Response(
                {"detail": f"SigmaRail universe schema is unavailable: {exc}"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(schema)
