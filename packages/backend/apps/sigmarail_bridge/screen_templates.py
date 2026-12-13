"""Authenticated, package-backed universe screen templates."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .views import _workspace_for_request


def _is_v3_query(spec: Any) -> bool:
    return isinstance(spec, dict) and spec.get("type") == "query" and spec.get("version") == 3


@lru_cache(maxsize=1)
def _load_catalog() -> dict[str, Any]:
    """The built-in screens: each one's version 3 query (ADR 0113 rules 1 and 4).

    SigmaRail owns the catalog and serves only version 3 bodies; a retired screen is not in it.
    The one listed id with no definition yet has no query, so it is not a screen here.
    """
    from sigmarail.features.template_catalog import list_templates, summary_row

    templates: list[dict[str, Any]] = []
    details: dict[str, dict[str, Any]] = {}
    for record in list_templates(kind="screener", include_body=True):
        spec = record.get("body")
        template_id = record.get("id")
        if not _is_v3_query(spec) or not isinstance(template_id, str) or not template_id:
            continue
        if template_id in details or not isinstance(record.get("title"), str) or not record["title"]:
            raise ValueError(f"invalid or duplicate screen template {template_id!r}")
        templates.append(summary_row(record))
        details[template_id] = {"id": template_id, "spec": spec}
    return {"schema_version": 3, "templates": templates, "details": details}


def packaged_universe_screens() -> list[dict[str, Any]]:
    """Return built-in templates in the saved-screen shape used by older clients.

    The templates are part of this Django application, so legacy shared-screen
    availability must not determine whether users can browse or load them.
    """
    catalog = _load_catalog()
    summaries = {template["id"]: template for template in catalog["templates"]}
    screens: list[dict[str, Any]] = []
    for template_id, detail in catalog["details"].items():
        summary = summaries[template_id]
        screens.append(
            {
                "id": template_id,
                "name": summary["label"],
                "description": summary.get("description", ""),
                "spec": detail["spec"],
                "is_system": True,
                "is_shared": False,
                "source_template_id": template_id,
                "category": "System",
            }
        )
    return screens


def screen_presets() -> list[dict[str, Any]]:
    """The built-in screens for ``GetSigmaRailScreenPresets``: id, title, description, status, query."""
    catalog = _load_catalog()
    return [
        {
            "id": template["id"],
            "title": template["label"],
            "description": template.get("description", ""),
            "status": template["status"],
            "query": catalog["details"][template["id"]]["spec"],
        }
        for template in catalog["templates"]
    ]


def screen_preset(preset_id: str) -> dict[str, Any] | None:
    """One built-in screen's id and version 3 query, by id or older short name; None when none."""
    from sigmarail.features.template_catalog import resolve_template_id

    tid = resolve_template_id(str(preset_id or "").strip().lower())
    detail = _load_catalog()["details"].get(tid)
    return None if detail is None else {"id": tid, "query": detail["spec"]}


def _catalog_response(request: Request) -> tuple[dict[str, Any] | None, Response | None]:
    _, error = _workspace_for_request(request)
    if error:
        return None, error
    try:
        return _load_catalog(), None
    except (ImportError, OSError, ValueError):
        return None, Response(
            {"detail": "The packaged universe screen catalog is unavailable."},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class UniverseScreenTemplatesView(APIView):
    """List built-in templates without contacting the legacy API service."""

    def get(self, request: Request) -> Response:
        catalog, error = _catalog_response(request)
        if error:
            return error
        assert catalog is not None
        return Response({"templates": catalog["templates"]})


class UniverseScreenTemplateView(APIView):
    """Return one built-in universe screen document from the packaged catalog."""

    def get(self, request: Request, template_id: str) -> Response:
        catalog, error = _catalog_response(request)
        if error:
            return error
        assert catalog is not None
        detail = catalog["details"].get(template_id)
        if detail is None:
            return Response({"detail": "Universe screen template not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(detail)
