"""Version 3 strategy authoring endpoints for Studio's slot editors (ADR 0004, 0025)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sigmarail_spec.authoring_v3 import v3_authoring

from . import strategy_store
from .views import _workspace_for_request


class StrategyV3AuthoringView(APIView):
    """Slots, actions, expression nodes and fields the version 3 editors render from."""

    def get(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        return Response(v3_authoring())


class StrategyV3ValidateView(APIView):
    """Validate a version 3 document without saving it: diagnostics by rule ID, rule and expression descriptions."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        if "document" not in body:
            return Response({"detail": "document is required"}, status=status.HTTP_400_BAD_REQUEST)
        document = body["document"]
        diagnostics = strategy_store.document_diagnostics(document)
        v3 = strategy_store.is_v3_document(document)
        rules = strategy_store.describe_rules(document) if v3 else {}
        expressions = strategy_store.describe_expressions(document) if v3 else {}
        # Design section 4.3: every problem located by rule ID, each rule's description, and
        # each expression's description by editor path (section 3.3), shown when collapsed.
        return Response({"valid": not diagnostics, "diagnostics": diagnostics, "rules": rules,
                         "expressions": expressions})
