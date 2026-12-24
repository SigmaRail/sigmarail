"""Version 3 strategy authoring endpoints for Studio's slot editors (ADR 0004, 0025)."""

from __future__ import annotations

import logging
from datetime import date

from pydantic import ValidationError
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from . import strategy_store
from .authoring_guide import strategy_authoring
from .views import _workspace_for_request

logger = logging.getLogger(__name__)


class StrategyV3AuthoringView(APIView):
    """Slots, actions, expression nodes and fields the version 3 editors render from."""

    def get(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        return Response(strategy_authoring())


class StrategyV3ValidateView(APIView):
    """Validate a version 3 document without saving it: diagnostics by rule ID, requirements, rule and expression
    descriptions."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        if "document" not in body:
            return Response({"detail": "document is required"}, status=status.HTTP_400_BAD_REQUEST)
        result = strategy_store.validate_document(body["document"])
        # Design section 4.3: every problem located by rule ID, each rule's description, and
        # each expression's description by editor path (section 3.3), shown when collapsed.
        return Response({"valid": result["runnable"], "diagnostics": result["diagnostics"],
                         "rules": result["rules"], "expressions": result["expressions"],
                         "requirements": result["requirements"]})


def _iso_date(body: dict, key: str) -> str | None:
    try:
        return date.fromisoformat(str(body.get(key) or "").strip()).isoformat()
    except ValueError:
        return None


def _universe_result(run, label: str) -> Response:
    """Run ``run(client_factory)``; an invalid document or query is 400, a warehouse failure 502.

    A query past the screen time limit is a clear 503 with ``code: query_time_limit`` (#420).
    """
    from sigmarail.universe_v3 import UniverseQueryError

    from .core_data import _screen_query_client_factory, is_query_time_limit_error, query_time_limit_response

    try:
        # One deadline for every client the run makes, across its threads.
        return Response(run(_screen_query_client_factory()))
    except UniverseQueryError as exc:
        return Response({"detail": str(exc), "diagnostics": exc.diagnostics}, status=status.HTTP_400_BAD_REQUEST)
    except (ValidationError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return Response({"detail": f"not a valid version 3 document: {exc}"}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as exc:
        if is_query_time_limit_error(exc):
            return query_time_limit_response(f"universe {label} query")
        logger.exception("SigmaRail v3 universe %s failed", label)
        return Response({"detail": f"The v3 universe {label} is unavailable."}, status=status.HTTP_502_BAD_GATEWAY)


class StrategyV3UniverseMembersView(APIView):
    """The Universe query's rows and sector summary on one session, as a run captures them (#193)."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        if not isinstance(body.get("document"), dict):
            return Response({"detail": "document must be an object"}, status=status.HTTP_400_BAD_REQUEST)
        as_of = _iso_date(body, "as_of")
        if as_of is None:
            return Response({"detail": "as_of must be a valid YYYY-MM-DD date"}, status=status.HTTP_400_BAD_REQUEST)
        from sigmarail.universe_v3_results import universe_members

        def run(factory):
            client = factory()
            try:
                return universe_members(body["document"], as_of, client=client)
            finally:
                client.close()

        return _universe_result(run, "members")


class StrategyV3UniverseHistoryView(APIView):
    """Members and members by sector per session over a window, as a run captures them (#193)."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        if not isinstance(body.get("document"), dict):
            return Response({"detail": "document must be an object"}, status=status.HTTP_400_BAD_REQUEST)
        start, end = _iso_date(body, "start_date"), _iso_date(body, "end_date")
        if start is None or end is None:
            return Response({"detail": "start_date and end_date must be valid YYYY-MM-DD dates"},
                            status=status.HTTP_400_BAD_REQUEST)
        from sigmarail.universe_v3_results import DEFAULT_MAX_POINTS, universe_history

        try:
            max_points = int(body.get("max_points") or DEFAULT_MAX_POINTS)
        except (TypeError, ValueError):
            return Response({"detail": "max_points must be a whole number"}, status=status.HTTP_400_BAD_REQUEST)

        def run(factory):
            client = factory()
            try:
                return universe_history(body["document"], start, end, max_points=max_points,
                                        client=client, client_factory=factory)
            finally:
                client.close()

        return _universe_result(run, "history")
