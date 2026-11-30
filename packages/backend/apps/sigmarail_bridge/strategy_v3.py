"""Version 3 strategy authoring endpoints for Studio's slot editors (ADR 0004, 0025)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sigmarail_spec.authoring_v3 import v3_authoring

from .views import _workspace_for_request, v3_document_diagnostics


class StrategyV3AuthoringView(APIView):
    """Slots, actions, expression nodes and fields the version 3 editors render from."""

    def get(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        return Response(v3_authoring())


class StrategyV3ValidateView(APIView):
    """Validate a version 3 document without saving it; diagnostics carry document paths."""

    def post(self, request: Request) -> Response:
        _, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        if "document" not in body:
            return Response({"detail": "document is required"}, status=status.HTTP_400_BAD_REQUEST)
        diagnostics = v3_document_diagnostics(body["document"])
        return Response({"valid": diagnostics is None, "diagnostics": diagnostics or []})
