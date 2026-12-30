from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import socket
import uuid
from datetime import date
from functools import partial

from django.db import IntegrityError
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.http.request import RawPostDataException
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils import timezone
from graphql_relay import from_global_id
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from sigmarail.features.backtest_runs import unknown_alpha_beta
from sigmarail_lab.run_failure import failure_reason

from apps.multitenancy.middleware import get_current_tenant_with_membership_check
from .models import (
    WorkspaceBrokerAccountReference,
    WorkspaceBacktestReference,
    WorkspaceDeploymentReference,
    WorkspaceOptimizerReference,
    WorkspaceScreen,
    WorkspaceStrategyReference,
)
from .in_process_api import InProcessDispatchError, dispatch_api_request
from . import evidence, promotion_gate, stored_screens, strategy_store
from .backtest_runs import finished_since, instant, job_fields, run_phase, run_schedule, run_sessions
from .deployments import START_KEYS, Reads, refusal_message, starting_account

logger = logging.getLogger(__name__)

# Set on the Django request by graphql._workspace_api_call; HTTP input can't reach it.
INTERNAL_JOB_ID_ATTRIBUTE = "_sigmarail_job_id"


class RuntimeIdentityView(APIView):
    """Expose non-secret build identity so a running API can certify its source."""

    def get(self, request):
        return Response(
            {
                "service": "sigmarail-api",
                "revision": os.environ.get("SIGMARAIL_BUILD_REVISION", "unknown"),
                "branch": os.environ.get("SIGMARAIL_BUILD_BRANCH", "unknown"),
                "source_tree": os.environ.get("SIGMARAIL_BUILD_TREE", "unknown"),
                "container": socket.gethostname(),
                "image": os.environ.get("SIGMARAIL_IMAGE_ID", "unknown"),
                "ports": {
                    "container": os.environ.get("SIGMARAIL_RUNTIME_API_CONTAINER_PORT", "5001"),
                    "published": os.environ.get("SIGMARAIL_RUNTIME_API_HOST_PORT", "unknown"),
                },
                "tailscale": {
                    "host": os.environ.get("SIGMARAIL_RUNTIME_TAILSCALE_HOST", "unknown"),
                    "port": os.environ.get("SIGMARAIL_RUNTIME_TAILSCALE_PORT", "unknown"),
                    "target": os.environ.get("SIGMARAIL_RUNTIME_TAILSCALE_TARGET", "unknown"),
                },
            }
        )


def _workspace_for_request(request: Request):
    relay_workspace_id = request.headers.get("X-Tenant-ID", "").strip()
    if not relay_workspace_id:
        return None, Response({"detail": "An active workspace is required."}, status=status.HTTP_400_BAD_REQUEST)

    try:
        workspace_type, workspace_id = from_global_id(relay_workspace_id)
    except (TypeError, ValueError):
        return None, Response({"detail": "The active workspace ID is invalid."}, status=status.HTTP_400_BAD_REQUEST)
    if workspace_type != "TenantType" or not workspace_id:
        return None, Response({"detail": "The active workspace ID is invalid."}, status=status.HTTP_400_BAD_REQUEST)

    try:
        workspace = get_current_tenant_with_membership_check(
            workspace_id,
            request.user,
            request._request,
        )
    except (TypeError, ValueError, ValidationError):
        workspace = None
    if workspace is None:
        return None, Response({"detail": "You are not a member of this workspace."}, status=status.HTTP_403_FORBIDDEN)
    return workspace, None


def _serialize_workspace_screen(screen: WorkspaceScreen) -> dict:
    return {
        "id": str(screen.id),
        "name": screen.name,
        "description": screen.description,
        "spec": screen.spec,
        "is_system": False,
        "is_shared": screen.is_shared,
        "category": "Workspace",
        "source_template_id": screen.source_template_id,
        "created_at": screen.created_at.isoformat() if screen.created_at else None,
        "updated_at": screen.updated_at.isoformat() if screen.updated_at else None,
    }


def _forwarded_request_body(request: Request) -> bytes | None:
    """Return a request body without rereading a stream already parsed by DRF."""
    raw_request = request._request
    raw_body = getattr(raw_request, "_body", None)
    if raw_body is not None:
        return raw_body or None

    try:
        body = raw_request.body
    except RawPostDataException:
        data = request.data
        content_type = (request.content_type or "").split(";", 1)[0].strip().lower()
        if content_type == "application/json" or content_type.endswith("+json"):
            return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if hasattr(data, "urlencode"):
            return data.urlencode().encode("utf-8") or None
        if isinstance(data, dict):
            from urllib.parse import urlencode

            return urlencode(data, doseq=True).encode("utf-8") or None
        return None
    return body or None


def _save_broker_account_metadata(reference, payload: dict, *, overwrite: bool) -> None:
    """Persist only the non-secret account fields owned by AppTension."""
    importing_legacy_profile = not reference.provider
    fields = {
        "provider": (32, ""),
        "data_provider": (32, ""),
        "environment": (16, "paper"),
        "display_name": (80, ""),
        "account_identifier": (128, ""),
    }
    updates = []
    for field, (limit, default) in fields.items():
        value = payload.get(field)
        if not isinstance(value, str):
            continue
        value = value.strip()[:limit] or default
        if overwrite or not getattr(reference, field):
            if getattr(reference, field) != value:
                setattr(reference, field, value)
                updates.append(field)
    active = payload.get("active")
    if isinstance(active, bool) and (overwrite or importing_legacy_profile) and reference.active != active:
        reference.active = active
        updates.append("active")
    if updates:
        reference.save(update_fields=[*updates, "updated_at"])


def _serialize_workspace_broker_account(profile: dict, reference) -> dict:
    """Use PostgreSQL account metadata while retaining live vault status."""
    return {
        **profile,
        "provider": reference.provider or profile.get("provider", ""),
        "data_provider": reference.data_provider or profile.get("data_provider", ""),
        "environment": reference.environment,
        "display_name": reference.display_name or profile.get("display_name", ""),
        "account_identifier": reference.account_identifier or profile.get("account_identifier", ""),
        "active": reference.active,
        "updated_at": reference.updated_at.isoformat() if reference.updated_at else profile.get("updated_at"),
    }


def _legacy_shared_screens(request: Request | None) -> list[dict]:
    response = _dispatch_domain_api("GET", "/api/screens/saved", request=request)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("screens"), list):
        raise ValueError("Shared screen catalog response has an invalid shape")
    records = payload["screens"]
    shared = []
    for record in records:
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("id"), (str, int))
            or not isinstance(record.get("name"), str)
            or not isinstance(record.get("spec"), dict)
        ):
            raise ValueError("Shared screen catalog contains an invalid screen")
        item = dict(record)
        if not item.get("is_system"):
            item["id"] = f"shared:{item.get('id', '')}"
            item["is_shared"] = True
            item["category"] = "Shared"
        shared.append(item)
    return shared


def _dispatch_domain_api(
    method: str,
    path: str,
    *,
    query: str = "",
    content: bytes | None = None,
    request: Request | None = None,
):
    headers = {}
    user = None
    session = None
    if request is not None:
        headers = {
            name: request.headers[name]
            for name in ("accept", "content-type", "x-tenant-id")
            if name in request.headers
        }
        user = request.user
        session = getattr(request._request, "session", None)
    return dispatch_api_request(
        method,
        path,
        query=query,
        content=content,
        user=user,
        session=session,
        headers=headers,
    )


def _domain_json_response(upstream) -> Response:
    try:
        payload = upstream.json()
    except ValueError:
        return Response(
            {"detail": "SigmaRail API returned an invalid JSON response."}, status=status.HTTP_502_BAD_GATEWAY
        )
    return Response(payload, status=upstream.status_code)


def _strategy_json(reference: WorkspaceStrategyReference) -> dict:
    """Serialize an authored strategy without consulting the analytical store."""
    algorithm_json = json.dumps(reference.spec or {}, separators=(",", ":"), sort_keys=True)
    pipeline_json = (
        json.dumps(reference.pipeline_document, separators=(",", ":"), sort_keys=True)
        if isinstance(reference.pipeline_document, dict)
        else ""
    )
    try:
        from screens.backtest import _parse_framework_slots
        from screens.backtest_jobs import _extract_screener_summary

        slot_summary = _parse_framework_slots(algorithm_json)
        screener_summary = _extract_screener_summary(algorithm_json)
    except Exception:
        slot_summary = {}
        screener_summary = {"has_screener": False, "source": None, "rules_count": 0, "order_by": None}
    return {
        "ir_id": reference.ir_id,
        "title": reference.title or reference.ir_id,
        "spec_schema_version": reference.spec_schema_version or 1,
        "notes": reference.notes,
        "category": reference.category or ("Custom Template" if reference.is_template else "Custom Spec"),
        "is_system": False,
        "is_template": reference.is_template,
        "has_pipeline": bool(reference.pipeline_document),
        # ADR 0025: version 3 documents are the only editable strategies; every other
        # stored strategy is read-only legacy history.
        "schema_status": "v3" if is_v3_strategy(reference) else "legacy",
        "created_at": reference.created_at.isoformat() if reference.created_at else None,
        "updated_at": reference.updated_at.isoformat() if reference.updated_at else None,
        "algorithm_json": algorithm_json,
        "spec": reference.spec or {},
        "pipeline_document": reference.pipeline_document,
        "pipeline_json": pipeline_json,
        "ir_content_hash": reference.content_hash or hashlib.sha256(algorithm_json.encode("utf-8")).hexdigest(),
        "compiler_version": reference.compiler_version,
        "lineage": {
            "parent_ir_id": reference.parent_ir_id or None,
            "parent_content_hash": reference.parent_content_hash or None,
            "mutation_type": reference.mutation_type or "init",
            "changelog_notes": reference.changelog_notes,
            "author_agent": "user",
        },
        "is_shared": reference.is_shared,
        "screener_summary": screener_summary,
        **slot_summary,
    }


#: A backtest of a schema 2 strategy is refused before any job is recorded (ADR 0025, #1007).
SCHEMA_2_RETIRED = ("This strategy is in the older format, which can no longer be backtested. Only version 3 "
                    "strategies run.")


def is_v3_strategy(reference) -> bool:
    """A saved strategy runs on the version 3 path only when it is a v3 document."""
    return strategy_store.is_v3_reference(reference)


def v3_document_diagnostics(document) -> list[dict] | None:
    """Validate a version 3 strategy document (ADR 0009); None when it can run."""
    # Every problem, located by rule ID, however incomplete the document is
    # (strategy-editing design, section 3.2).
    return strategy_store.document_diagnostics(document) or None


def _v3_run_spec(request_payload: dict, extra_env: dict, run_costs) -> tuple[dict | None, str | None]:
    """The run spec a version 3 job carries (ADR 0007): no field falls back to a default.

    The worker completes ``data_snapshot`` with the ClickHouse source it captures from (ADR 0159).
    """
    missing = [name for name in ("initial-cash", "benchmark") if name not in extra_env]
    if missing:
        return None, (
            "A version 3 backtest states its run settings; missing " + ", ".join(missing)
            + " (ADR 0007: there are no defaults)."
        )
    cash = float(extra_env["initial-cash"])
    return {
        "start": str(request_payload["start_date"]),
        "end": str(request_payload["end_date"]),
        "cash": cash,
        "benchmark": str(extra_env["benchmark"]).strip().upper(),
        "costs": run_costs.to_dict(),
        # The only brokerage model the harness maps today (sigmarail_lab.v3.run_package).
        "brokerage": {"model": "default", "account_type": "cash"},
    }, None


def _accessible_strategy(workspace, user, ir_id: str):
    reference = WorkspaceStrategyReference.objects.filter(ir_id=ir_id).first()
    if reference is None or reference.tenant_id != workspace.id:
        return None
    if reference.owner_user_id != user.id and not reference.is_shared and not reference.is_template:
        return None
    if not isinstance(reference.spec, dict):
        return None
    return reference


class WorkspaceStrategySpecsView(APIView):
    """Authoritative strategy catalog and saves in AppTension PostgreSQL."""

    def get(self, request: Request) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        try:
            limit = max(1, min(int(request.query_params.get("limit") or 50), 200))
        except (TypeError, ValueError):
            return Response({"detail": "limit must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
        search = request.query_params.get("search", "").strip().casefold()
        references = WorkspaceStrategyReference.objects.filter(tenant=workspace).filter(
            Q(owner_user=request.user) | Q(is_shared=True) | Q(is_template=True)
        ).exclude(spec__isnull=True)
        records = [_strategy_json(reference) for reference in references]
        if search:
            records = [
                record for record in records
                if search in " ".join((record["ir_id"], record["title"], record["notes"], record["category"])).casefold()
            ]
        template_filter = request.query_params.get("is_template")
        if template_filter is not None:
            want_templates = template_filter.casefold() in {"true", "1", "yes"}
            records = [record for record in records if record["is_template"] is want_templates]
        records.sort(key=lambda record: (record["created_at"] or "", record["ir_id"]), reverse=True)
        return Response({"specs": records[:limit], "count": min(len(records), limit), "total": len(records)})

    def post(self, request: Request) -> Response:
        """Save a whole version 3 document (strategy-editing design, section 4.3).

        Problems beyond the outline don't refuse the save; they come back as diagnostics.
        """
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        if not isinstance(body.get("spec"), dict):
            return Response({"detail": "spec must be an object", "code": "invalid_request"},
                            status=status.HTTP_400_BAD_REQUEST)
        if body.get("pipeline_document") is not None:
            return Response({"detail": "A version 3 strategy document is saved as spec alone; pipeline_document "
                             "is legacy (ADR 0025).", "code": "unsupported_version"},
                            status=status.HTTP_400_BAD_REQUEST)
        try:
            result = strategy_store.save_document(
                workspace, request.user, body.get("ir_id"), body.get("title"), body["spec"],
                body.get("expected_hash"), _save_source(request),
                metadata={key: body.get(key) for key in strategy_store.METADATA_FIELDS},
            )
        except strategy_store.StoreError as exc:
            return Response(exc.as_dict(), status=exc.status)
        return Response(_strategy_json(result.reference) | result.as_dict(),
                        status=status.HTTP_201_CREATED if result.created else status.HTTP_200_OK)


def _optional_float(value):
    if value is None or value == "":
        return None
    return float(value)


class WorkspaceBacktestRunsView(APIView):
    """The workspace's backtest runs (``GET /api/backtests/runs``)."""

    def get(self, request: Request) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        query = request.query_params
        try:
            filters = {
                "limit": max(1, min(int(query.get("limit") or 50), 500)),
                "min_sharpe": _optional_float(query.get("min_sharpe")),
                "min_return": _optional_float(query.get("min_return")),
                "max_dd": _optional_float(query.get("max_dd")),
            }
        except (TypeError, ValueError):
            return Response({"detail": "limit, min_sharpe, min_return and max_dd must be numbers"},
                            status=status.HTTP_400_BAD_REQUEST)
        for key in ("strategy_id", "ir_id", "ir_content_hash", "status", "run_type"):
            filters[key] = (query.get(key) or "").strip() or None
        filters["include_jobs"] = query.get("include_jobs", "true").lower() in ("true", "1", "yes")

        from .backtest_runs import list_workspace_backtest_runs
        from .core_data import _clickhouse_client

        try:
            client = _clickhouse_client()
        except RuntimeError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            return Response(list_workspace_backtest_runs(
                workspace, client, user=request.user, search=query.get("search"), **filters))
        except Exception as exc:  # noqa: BLE001 - a warehouse failure must never read as an empty list
            logger.exception("Backtest run list failed")
            return Response({"detail": f"ClickHouse error: {exc}"}, status=status.HTTP_502_BAD_GATEWAY)
        finally:
            client.close()


def _save_source(request: Request) -> str:
    """``studio`` for a signed-in browser (the access-token cookie or a session), else ``api``.

    This only attributes the save; it grants nothing. MCP saves never come through here.
    """
    from django.conf import settings
    from rest_framework.authentication import SessionAuthentication

    from apps.users.authentication import JSONWebTokenCookieAuthentication

    authenticator = getattr(request, "successful_authenticator", None)
    if isinstance(authenticator, (JSONWebTokenCookieAuthentication, SessionAuthentication)):
        return "studio"
    return "studio" if request.COOKIES.get(settings.ACCESS_TOKEN_COOKIE) else "api"


class WorkspaceStrategyEditView(APIView):
    """Apply edit operations to a saved version 3 document (design section 4.3, ADR 0026 rule 5)."""

    def post(self, request: Request, ir_id: str) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        try:
            result = strategy_store.edit_document(
                workspace, request.user, ir_id, body.get("expected_hash"), body.get("operations"), "api",
            )
        except strategy_store.StoreError as exc:
            return Response(exc.as_dict(), status=exc.status)
        return Response(result.as_dict())


class WorkspaceStrategySpecDetailView(APIView):
    """Read a strategy version from its PostgreSQL source of truth."""

    def get(self, request: Request, ir_id: str) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        reference = _accessible_strategy(workspace, request.user, ir_id)
        if reference is None:
            return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(_strategy_json(reference) | {"last_saved": strategy_store.last_saved(reference)})


# A stored query held with parameters or definitions (#1142 words): read from the row's shape.
HOLDS_PARAMETERS = (
    "It uses parameters or named definitions, which a saved screen can't hold. "
    "Rebuild it without them in the query editor and save it again."
)


def _unlisted_reason(spec) -> str | None:
    """Why a stored screen that isn't a version 3 query can't be listed.

    A query held with parameters or definitions says so, from its shape. Otherwise the conversion's
    own sentence, read when the list is read until stage 4 deletes the converter (ADR 0113 rules 5
    and 7). None only for a screen that converts and that ``convert_saved_screens`` hasn't
    rewritten yet, a ``{query}`` holder with nothing else included.
    """
    if not isinstance(spec, dict):
        return None
    if "query" in spec:
        return HOLDS_PARAMETERS if spec.get("params") or spec.get("defs") else None
    from sigmarail_spec.screen_to_v3 import screen_to_v3_query

    answer = screen_to_v3_query(spec)
    return None if answer.get("usable") else answer.get("reason")


def _screen_refusal(spec) -> Response | None:
    """A 400 with the checker's diagnostics when ``spec`` can't be saved as a screen (0104 rule 4)."""
    problems = stored_screens.check_screen(spec)
    if not problems:
        return None
    first = problems[0]
    more = f" (+{len(problems) - 1} more)" if len(problems) > 1 else ""
    return Response(
        {"detail": f"{first['path']}: {first['message']}{more}", "code": "invalid_universe_query",
         "diagnostics": problems},
        status=status.HTTP_400_BAD_REQUEST,
    )


class WorkspaceSavedScreensView(APIView):
    """The built-in screens and the person's and the workspace's shared screens, each a version 3
    query (ADR 0113 rule 1). ``unlisted`` names the person's own stored screens that aren't."""

    def get(self, request: Request) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        listed, unlisted = [], []
        for screen in WorkspaceScreen.objects.filter(tenant=workspace).filter(
            Q(owner_user=request.user) | Q(is_shared=True)
        ):
            if stored_screens.screen_query(screen.spec) is not None:
                listed.append(_serialize_workspace_screen(screen))
            elif screen.owner_user_id == request.user.pk:
                unlisted.append({"id": str(screen.id), "name": screen.name, "reason": _unlisted_reason(screen.spec)})
        from .screen_templates import packaged_universe_screens

        records = packaged_universe_screens() + listed
        return Response({"screens": records, "count": len(records), "unlisted": unlisted})

    def post(self, request: Request) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        name = str(body.get("name") or "").strip()
        spec = body.get("spec")
        if not name:
            return Response({"detail": "name is required"}, status=status.HTTP_400_BAD_REQUEST)
        refused = _screen_refusal(spec)
        if refused is not None:
            return refused
        try:
            screen = WorkspaceScreen.objects.create(
                tenant=workspace,
                created_by=request.user,
                owner_user=request.user,
                name=name,
                description=str(body.get("description") or "").strip(),
                spec=spec,
                source_template_id=str(body.get("source_template_id") or "").strip(),
            )
        except IntegrityError:
            return Response(
                {"detail": f"A screen named {name!r} already exists in this workspace."},
                status=status.HTTP_409_CONFLICT,
            )
        stored_screens.screen_saved(screen.id, screen.spec)
        return Response(_serialize_workspace_screen(screen), status=status.HTTP_201_CREATED)


class WorkspaceSavedScreenDetailView(APIView):
    """Update/delete a workspace screen; saving a shared screen creates a copy."""

    def put(self, request: Request, screen_id: str) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        body = request.data if isinstance(request.data, dict) else {}
        name = str(body.get("name") or "").strip()
        spec = body.get("spec")
        if not name:
            return Response({"detail": "name is required"}, status=status.HTTP_400_BAD_REQUEST)
        refused = _screen_refusal(spec)
        if refused is not None:
            return refused

        if screen_id.startswith("shared:"):
            return WorkspaceSavedScreensView().post(request)

        try:
            screen = WorkspaceScreen.objects.get(id=screen_id, tenant=workspace, owner_user=request.user)
        except (WorkspaceScreen.DoesNotExist, ValueError, ValidationError):
            if WorkspaceScreen.objects.filter(id=screen_id, tenant=workspace, is_shared=True).exclude(
                owner_user=request.user
            ).exists():
                return WorkspaceSavedScreensView().post(request)  # saving a shared screen saves a copy
            return Response({"detail": "Saved screen not found."}, status=status.HTTP_404_NOT_FOUND)
        if stored_screens.screen_query(screen.spec) is None:
            # Unlisted: stored unchanged and not opened (ADR 0113 rule 5).
            return Response({"detail": "Saved screen not found."}, status=status.HTTP_404_NOT_FOUND)
        previous_spec = screen.spec
        screen.name = name
        screen.spec = spec
        screen.description = str(body.get("description") or screen.description).strip()
        screen.source_template_id = str(body.get("source_template_id") or screen.source_template_id).strip()
        try:
            screen.save(update_fields=["name", "spec", "description", "source_template_id", "updated_at"])
        except IntegrityError:
            return Response(
                {"detail": f"A screen named {name!r} already exists in this workspace."},
                status=status.HTTP_409_CONFLICT,
            )
        stored_screens.screen_saved(screen.id, screen.spec, previous_spec)
        return Response(_serialize_workspace_screen(screen))

    def delete(self, request: Request, screen_id: str) -> Response:
        workspace, error = _workspace_for_request(request)
        if error:
            return error
        if screen_id.startswith("shared:"):
            return Response({"detail": "Shared screens cannot be deleted."}, status=status.HTTP_403_FORBIDDEN)
        try:
            screen = WorkspaceScreen.objects.get(id=screen_id, tenant=workspace, owner_user=request.user)
        except (WorkspaceScreen.DoesNotExist, ValueError, ValidationError):
            return Response({"detail": "Saved screen not found."}, status=status.HTTP_404_NOT_FOUND)
        screen_id_, spec_ = screen.id, screen.spec
        screen.delete()
        stored_screens.screen_deleted(screen_id_, spec_)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DomainAPIRouteView(APIView):
    """Authenticated AppTension route for existing in-process domain views."""

    request_headers = ("accept", "content-type", "if-match", "if-none-match", "x-tenant-id")
    response_headers = ("content-type", "cache-control", "etag", "last-modified", "retry-after")

    def get(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def head(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def options(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def post(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def put(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def patch(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def delete(self, request: Request, **kwargs) -> HttpResponse:
        return self._dispatch(request)

    def _dispatch(self, request: Request) -> HttpResponse:
        workspace, workspace_error = _workspace_for_request(request)
        if workspace_error:
            return workspace_error

        path = request.path_info.removeprefix("/api/").strip("/")
        # HEAD answers for the same record as GET, so every GET check applies to it.
        method = "GET" if request.method == "HEAD" else request.method
        forwarded_content = _forwarded_request_body(request)

        # AppTension/PostgreSQL owns job lifecycle state. ClickHouse is used
        # below only for completed analytical run data.
        if method == "GET" and path == "backtests/jobs":
            try:
                limit = max(1, min(int(request.query_params.get("limit") or 20), 200))
            except (TypeError, ValueError):
                return Response({"detail": "limit must be an integer"}, status=status.HTTP_400_BAD_REQUEST)
            jobs = WorkspaceBacktestReference.objects.filter(tenant=workspace)
            # The count is over every job of the workspace, whatever ``limit`` and ``status`` say.
            counted = {}
            since_text = request.query_params.get("finished_since", "").strip()
            if since_text:
                since = instant(since_text)
                if since is None:
                    return Response({"detail": "finished_since must be an ISO 8601 time"}, status=status.HTTP_400_BAD_REQUEST)
                counted = {"finished_since": finished_since(jobs, since)}
            status_filter = request.query_params.get("status", "").strip()
            if status_filter:
                jobs = jobs.filter(status=status_filter)
            records = []
            reads = Reads(workspace, request.user)
            for job in jobs[:limit]:
                fields = job_fields(job, reads)
                progress = fields["progress"]
                records.append({
                    **fields,
                    "submitted_at": fields["created_at"],
                    # The worker's progress keys are served flat too, as before; the lines after
                    # them are the job's own and are never replaced by a progress key.
                    **progress,
                    **{key: fields[key] for key in ("error_message", "failure", "schedule")},
                    "result_summary": unknown_alpha_beta(job.result_summary),
                    "lean_output_path": progress.get("lean_output_path", ""),
                    "is_shared": False,
                    "phase": run_phase(job.status, progress),
                    "sessions": run_sessions(progress),
                    "evidence": evidence.run_evidence(job),
                })
            return Response({"jobs": records, "count": len(records), **counted})

        direct_job_match = re.fullmatch(r"backtests/jobs/([^/]+)", path)
        if method == "GET" and direct_job_match:
            job = WorkspaceBacktestReference.objects.filter(
                tenant=workspace,
            ).filter(
                Q(job_id=direct_job_match.group(1)) | Q(run_id=direct_job_match.group(1))
            ).first()
            if job is None:
                return Response({"detail": "not found"}, status=status.HTTP_404_NOT_FOUND)
            progress = job.progress if isinstance(job.progress, dict) else {}
            return Response({
                "job_id": job.job_id,
                "run_id": job.run_id or job.job_id,
                "ir_id": job.ir_id,
                "status": job.status,
                **(job.configuration if isinstance(job.configuration, dict) else {}),
                **progress,
                "progress": progress,
                "error_message": job.error_message,
                "failure": failure_reason(job.status, job.error_message),
                "strategy_content_hash": job.strategy_content_hash,
                "result_summary": unknown_alpha_beta(job.result_summary),
                "is_shared": False,
                "schedule": run_schedule(job.strategy_snapshot),
                "phase": run_phase(job.status, progress),
                "sessions": run_sessions(progress),
                "evidence": evidence.run_evidence(job),
            })

        if method == "GET" and (head_match := re.fullmatch(r"backtests/specs/([^/]+)/head", path)):
            reference = _accessible_strategy(workspace, request.user, head_match.group(1))
            if reference is None:
                return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
            record = _strategy_json(reference)
            return Response({
                "ir_id": reference.ir_id,
                "ir_content_hash": record["ir_content_hash"],
                "updated_at": record["updated_at"],
                "title": record["title"],
                "last_saved": strategy_store.last_saved(reference),
            })

        if request.method == "POST" and (ops_match := re.fullmatch(r"backtests/specs/([^/]+)/pipeline-ops", path)):
            reference = _accessible_strategy(workspace, request.user, ops_match.group(1))
            if reference is None:
                return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
            body = request.data if isinstance(request.data, dict) else {}
            ops = body.get("ops")
            if not isinstance(ops, list) or not ops:
                return Response({"detail": "ops must be a non-empty array"},
                                status=status.HTTP_400_BAD_REQUEST)
            current = _strategy_json(reference)["ir_content_hash"]
            expected_hash = str(body.get("expected_hash") or "").strip()
            if expected_hash and expected_hash != current:
                return Response({"detail": "expected_hash mismatch", "ir_content_hash": current,
                                 "code": "conflict"}, status=status.HTTP_409_CONFLICT)
            if not isinstance(reference.pipeline_document, dict):
                return Response({"detail": "spec has no authored pipeline_document",
                                 "code": "missing_pipeline"}, status=status.HTTP_400_BAD_REQUEST)
            try:
                from screens.pipeline_ops import apply_pipeline_ops, compile_and_hash

                patched, changelog = apply_pipeline_ops(reference.pipeline_document, ops)
                compiled, _ = compile_and_hash(patched)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            raw = json.dumps(compiled, separators=(",", ":"), sort_keys=True)
            new_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            out = {
                "ir_id": reference.ir_id,
                "dry_run": bool(body.get("dry_run", True)),
                "pipeline_document": patched,
                "spec": compiled,
                "ir_content_hash": new_hash,
                "previous_hash": current,
                "changelog": changelog,
            }
            if out["dry_run"]:
                return Response(out)
            # Once a strategy has produced a run, preserve the exact version
            # used by that run. Pipeline edits create a lineage-linked fork.
            saved_reference = reference
            if WorkspaceBacktestReference.objects.filter(ir_id=reference.ir_id).exists():
                version = 2
                while WorkspaceStrategyReference.objects.filter(
                    ir_id=f"{reference.ir_id}-v{version}"
                ).exists():
                    version += 1
                saved_reference = WorkspaceStrategyReference.objects.create(
                    tenant=workspace,
                    created_by=request.user,
                    owner_user=request.user,
                    ir_id=f"{reference.ir_id}-v{version}",
                    title=reference.title,
                    notes=reference.notes,
                    category=reference.category,
                    tags=reference.tags,
                    spec_schema_version=reference.spec_schema_version,
                    compiler_version=reference.compiler_version,
                    parent_ir_id=reference.ir_id,
                    parent_content_hash=reference.content_hash,
                    mutation_type="fork",
                    changelog_notes=str(body.get("changelog_notes") or "Pipeline edit fork"),
                    is_template=False,
                    synced=True,
                )
            saved_reference.pipeline_document = patched
            saved_reference.spec = compiled
            saved_reference.content_hash = new_hash
            if saved_reference is reference:
                saved_reference.changelog_notes = str(body.get("changelog_notes") or reference.changelog_notes)
                saved_reference.mutation_type = "edit"
            saved_reference.save(update_fields=[
                "pipeline_document", "spec", "content_hash", "changelog_notes", "mutation_type", "updated_at",
            ])
            out["ir_id"] = saved_reference.ir_id
            out["saved"] = _strategy_json(saved_reference)
            return Response(out)

        backtest_reference = None
        approval_run_reference = None
        optimizer_snapshot = None
        deployment_reference = None
        deployment_reference_created = False
        broker_account_reference = None
        broker_account_created = False
        request_payload = None
        # A version 3 promotion gate or deployment is answered here, not by Studio (#616).
        local_upstream = None

        job_match = re.match(r"^backtests/jobs/([^/]+)(?:/(.*))?$", path)
        run_match = re.match(r"^backtests/runs/([^/]+)(?:/|$)", path)
        optimizer_match = re.match(r"^backtests/optimize/sessions/([^/]+)(?:/|$)", path)
        record_id = job_match.group(1) if job_match else run_match.group(1) if run_match else None
        record_reference = (
            WorkspaceBacktestReference.objects.filter(Q(job_id=record_id) | Q(run_id=record_id)).first()
            if record_id
            else None
        )
        if record_reference is not None and record_reference.tenant_id != workspace.id:
            return Response({"detail": "Backtest record not found."}, status=status.HTTP_404_NOT_FOUND)
        if record_id and record_reference is None:
            # Legacy ClickHouse rows without a PostgreSQL ownership record have
            # no trustworthy tenant mapping. Keep them quarantined until an
            # operator explicitly assigns them to a workspace.
            return Response({"detail": "Backtest record not found."}, status=status.HTTP_404_NOT_FOUND)
        optimizer_reference = (
            WorkspaceOptimizerReference.objects.filter(session_id=optimizer_match.group(1)).first()
            if optimizer_match
            else None
        )
        if optimizer_reference is not None and optimizer_reference.tenant_id != workspace.id:
            return Response({"detail": "Optimizer session not found."}, status=status.HTTP_404_NOT_FOUND)
        if optimizer_match and optimizer_reference is None:
            return Response({"detail": "Optimizer session not found."}, status=status.HTTP_404_NOT_FOUND)
        deployment_match = re.match(r"^live/deployments/([^/]+)(?:/|$)", path)
        deployment_reference = (
            WorkspaceDeploymentReference.objects.filter(deployment_id=deployment_match.group(1)).first()
            if deployment_match
            else None
        )
        if deployment_reference is not None and deployment_reference.tenant_id != workspace.id:
            return Response({"detail": "Deployment not found."}, status=status.HTTP_404_NOT_FOUND)
        if deployment_match and deployment_reference is None:
            return Response({"detail": "Deployment not found."}, status=status.HTTP_404_NOT_FOUND)
        broker_account_match = re.match(r"^live/accounts/([^/]+)(?:/(.*))?$", path)
        broker_profile_id = broker_account_match.group(1) if broker_account_match else None
        if broker_profile_id:
            broker_account_reference = WorkspaceBrokerAccountReference.objects.filter(
                profile_id=broker_profile_id
            ).first()
            if broker_account_reference is not None and broker_account_reference.tenant_id != workspace.id:
                return Response({"detail": "Broker account profile not found."}, status=status.HTTP_404_NOT_FOUND)
            if request.method in {"PATCH", "DELETE"} or (
                request.method == "POST" and bool(broker_account_match.group(2))
            ):
                if broker_account_reference is None:
                    return Response(
                        {
                            "detail": "Unowned local broker profiles are read-only. "
                            "Create a workspace profile to manage credentials."
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
        if method == "GET" and path == "backtests/compare":
            requested_run_ids = [
                item.strip() for item in request.query_params.get("run_ids", "").split(",") if item.strip()
            ]
            if any(
                not WorkspaceBacktestReference.objects.filter(
                    (Q(job_id=run_id) | Q(run_id=run_id)), tenant=workspace
                ).exists()
                for run_id in requested_run_ids
            ):
                return Response({"detail": "Backtest record not found."}, status=status.HTTP_404_NOT_FOUND)
        if method == "GET" and path == "live/promotion-gate":
            ir_id = request.query_params.get("ir_id", "").strip()
            run_id = request.query_params.get("approval_backtest_run_id", "").strip()
            strategy_reference = WorkspaceStrategyReference.objects.filter(ir_id=ir_id).first() if ir_id else None
            run_reference = (
                WorkspaceBacktestReference.objects.filter(Q(job_id=run_id) | Q(run_id=run_id)).first()
                if run_id
                else None
            )
            if ir_id and strategy_reference is None:
                return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
            if strategy_reference is not None and (
                strategy_reference.tenant_id != workspace.id
                or (strategy_reference.owner_user_id != request.user.id and not strategy_reference.is_shared)
            ):
                return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
            if run_reference is not None and run_reference.tenant_id != workspace.id:
                return Response({"detail": "Backtest record not found."}, status=status.HTTP_404_NOT_FOUND)
            if run_id and run_reference is None:
                return Response({"detail": "Backtest record not found."}, status=status.HTTP_404_NOT_FOUND)
            if (
                strategy_reference is not None
                and run_reference is not None
                and isinstance(strategy_reference.spec, dict)
                and is_v3_strategy(strategy_reference)
            ):
                # ADR 0026: the gate checks the approval run's stored copy, not the current revision.
                local_upstream = partial(promotion_gate.promotion_gate_response, strategy_reference, run_reference)

        # Backtest submission, optimizer launch, and paper deployment accept a
        # strategy ID in the request body instead of the URL. Keep those write
        # paths inside the same workspace boundary as spec edits.
        if request.method in {"POST", "PUT", "PATCH"}:
            if path in {
                "backtests/jobs",
                "backtests/optimize",
                "live/deployments",
                "live/accounts",
                "live/local-runtime",
            }:
                try:
                    request_payload = json.loads(request.body or b"{}")
                except (TypeError, ValueError):
                    request_payload = None
            body_strategy_key = {
                "backtests/jobs": "ir_id",
                "backtests/optimize": "base_ir_id",
                "live/deployments": "ir_id",
            }.get(path)
            if body_strategy_key and isinstance(request_payload, dict):
                ir_id = str(request_payload.get(body_strategy_key) or "").strip()
                if ir_id:
                    reference = WorkspaceStrategyReference.objects.filter(ir_id=ir_id).first()
                    if path == "live/deployments" and reference is not None and (
                        reference.tenant_id != workspace.id
                        or (reference.owner_user_id != request.user.id and not reference.is_shared)
                    ):
                        return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
                    if path == "live/deployments" and not _accessible_strategy(
                        workspace, request.user, ir_id
                    ):
                        return Response(
                            {"detail": "This action requires a saved strategy version in this workspace."},
                            status=status.HTTP_404_NOT_FOUND,
                        )
                    if reference is not None and (
                        not reference.synced
                        or reference.tenant_id != workspace.id
                        or (reference.owner_user_id != request.user.id and not reference.is_shared)
                    ):
                        return Response(
                            {"detail": "Strategy spec not found."},
                            status=status.HTTP_404_NOT_FOUND,
                        )

            if path == "live/deployments" and isinstance(request_payload, dict):
                approval_run_id = str(request_payload.get("approval_backtest_run_id") or "").strip()
                ir_id = str(request_payload.get("ir_id") or "").strip()
                strategy_reference = _accessible_strategy(workspace, request.user, ir_id) if ir_id else None
                if strategy_reference is None:
                    return Response(
                        {"detail": "Deployment requires a saved strategy version in this workspace."},
                        status=status.HTTP_404_NOT_FOUND,
                    )
                run_reference = (
                    WorkspaceBacktestReference.objects.filter(
                        Q(job_id=approval_run_id) | Q(run_id=approval_run_id)
                    ).first()
                    if approval_run_id
                    else None
                )
                # A deployment runs the exact document its approval run used, which may differ
                # from the strategy's current document (ADR 0026 rule 2; design section 4.4).
                if not approval_run_id:
                    return Response({"detail": "A deployment requires an approval backtest run.",
                                     "code": "approval_run_required"}, status=status.HTTP_400_BAD_REQUEST)
                if run_reference is None or run_reference.tenant_id != workspace.id:
                    return Response({"detail": "Backtest record not found."}, status=status.HTTP_404_NOT_FOUND)
                if run_reference.ir_id != strategy_reference.ir_id:
                    return Response({"detail": "The approval run belongs to a different strategy.",
                                     "code": "approval_run_mismatch"}, status=status.HTTP_409_CONFLICT)
                if not isinstance(run_reference.strategy_snapshot, dict):
                    return Response({"detail": "The approval run has no stored copy of its strategy.",
                                     "code": "approval_run_without_snapshot"}, status=status.HTTP_409_CONFLICT)
                approval_run_reference = run_reference
                if is_v3_strategy(strategy_reference):
                    # The same rules as the start mutation (ADR 0150 rule 2): both are stated, and
                    # only the start itself writes the rest of the deployment's record.
                    account, refused = starting_account(request_payload.get("starting_cash"),
                                                        request_payload.get("account_type"))
                    if refused is not None:
                        code, detail = refused
                        return Response({"detail": f"{code}: {detail}", "code": code,
                                         "message": refusal_message(code)}, status=status.HTTP_400_BAD_REQUEST)
                    request_payload = {key: value for key, value in request_payload.items()
                                       if key not in {"account_profile_id", *START_KEYS}} | account

            if path == "backtests/optimize" and isinstance(request_payload, dict):
                # ADR 0027 rule 3: optimization admission refuses a document with any diagnostic,
                # before anything is forwarded or recorded.
                base_ir_id = str(request_payload.get("base_ir_id") or "").strip()
                base_strategy = _accessible_strategy(workspace, request.user, base_ir_id) if base_ir_id else None
                if base_strategy is not None:
                    if not is_v3_strategy(base_strategy):
                        # ADR 0025: schema 2 is retired; its runs can only fail (#1007).
                        return Response({"detail": SCHEMA_2_RETIRED, "code": "schema_2_retired"},
                                        status=status.HTTP_400_BAD_REQUEST)
                    diagnostics = v3_document_diagnostics(base_strategy.spec)
                    if diagnostics is not None:
                        return Response(
                            {"detail": "The saved version 3 strategy document is not runnable.",
                             "code": "invalid_strategy_document", "diagnostics": diagnostics},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    optimizer_snapshot = (base_strategy.spec, base_strategy.content_hash
                                          or strategy_store.content_hash(base_strategy.spec))

            if path == "live/local-runtime" and isinstance(request_payload, dict):
                action = str(request_payload.get("action") or "").strip()
                if action != "stop":
                    return Response(
                        {"detail": "Remote deployment starts and liquidation are disabled during migration."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                deployment_id = str(request_payload.get("deployment_id") or "").strip()
                deployment_reference = WorkspaceDeploymentReference.objects.filter(
                    deployment_id=deployment_id
                ).first()
                if deployment_reference is None or deployment_reference.tenant_id != workspace.id:
                    return Response({"detail": "Deployment not found."}, status=status.HTTP_404_NOT_FOUND)

            if path == "live/accounts" and isinstance(request_payload, dict):
                environment = str(request_payload.get("environment") or "paper").strip().lower()
                if environment != "paper":
                    return Response(
                        {"detail": "AppTension can manage paper brokerage profiles only."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                profile_id = str(request_payload.get("id") or "").strip()
                if profile_id:
                    broker_account_reference = WorkspaceBrokerAccountReference.objects.filter(
                        profile_id=profile_id
                    ).first()
                    if broker_account_reference is None or broker_account_reference.tenant_id != workspace.id:
                        return Response(
                            {
                                "detail": "Unowned local broker profiles are read-only. "
                                "Create a workspace profile to manage credentials."
                            },
                            status=status.HTTP_403_FORBIDDEN,
                        )
                else:
                    profile_id = str(uuid.uuid4())
                    request_payload["id"] = profile_id
                    try:
                        broker_account_reference = WorkspaceBrokerAccountReference.objects.create(
                            tenant=workspace,
                            created_by=request.user,
                            profile_id=profile_id,
                        )
                    except IntegrityError:
                        return Response(
                            {"detail": "This broker account profile ID is already registered."},
                            status=status.HTTP_409_CONFLICT,
                        )
                    broker_account_created = True
                    forwarded_content = json.dumps(request_payload, separators=(",", ":")).encode("utf-8")

            if path == "backtests/jobs" and isinstance(request_payload, dict):
                ir_id = str(request_payload.get("ir_id") or "").strip()
                if not ir_id:
                    return Response({"detail": "ir_id is required."}, status=status.HTTP_400_BAD_REQUEST)
                strategy = _accessible_strategy(workspace, request.user, ir_id)
                if strategy is None:
                    return Response({"detail": "Strategy spec not found in this workspace."},
                                    status=status.HTTP_404_NOT_FOUND)
                if not is_v3_strategy(strategy):
                    # ADR 0025: schema 2 is retired; only a version 3 strategy runs (#1007).
                    return Response({"detail": SCHEMA_2_RETIRED, "code": "schema_2_retired"},
                                    status=status.HTTP_400_BAD_REQUEST)
                # The server names the run. Only an in-process caller can set this attribute;
                # a job_id in the request body is ignored.
                job_id = getattr(request._request, INTERNAL_JOB_ID_ATTRIBUTE, None) or str(uuid.uuid4())
                algorithm_json = json.dumps(strategy.spec, separators=(",", ":"), sort_keys=True)
                strategy_hash = strategy.content_hash or hashlib.sha256(
                    algorithm_json.encode("utf-8")
                ).hexdigest()
                extra_env = request_payload.get("extra_env")
                if extra_env is None:
                    extra_env = {}
                if not isinstance(extra_env, dict):
                    return Response({"detail": "extra_env must be an object"},
                                    status=status.HTTP_400_BAD_REQUEST)
                start_date = str(request_payload.get("start_date") or "").strip()
                end_date = str(request_payload.get("end_date") or "").strip()
                try:
                    parsed_start = date.fromisoformat(start_date)
                    parsed_end = date.fromisoformat(end_date)
                except ValueError:
                    return Response(
                        {"detail": "start_date and end_date must use YYYY-MM-DD format."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if parsed_end < parsed_start:
                    return Response(
                        {"detail": "end_date must be on or after start_date."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # Only persist settings supported by both the UI and the
                # isolated LEAN runner. Never let a request inject arbitrary
                # environment variables into the worker/container.
                evaluation = {}
                unknown_settings = set(extra_env) - {"initial-cash", "benchmark"}
                if unknown_settings:
                    return Response(
                        {"detail": "Unsupported backtest settings: " + ", ".join(sorted(unknown_settings))},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if "initial-cash" in extra_env:
                    try:
                        cash = float(extra_env["initial-cash"])
                    except (TypeError, ValueError):
                        return Response({"detail": "initial-cash must be a positive number."},
                                        status=status.HTTP_400_BAD_REQUEST)
                    if not (0 < cash <= 1_000_000_000_000):
                        return Response({"detail": "initial-cash must be a positive number."},
                                        status=status.HTTP_400_BAD_REQUEST)
                    evaluation["initial-cash"] = str(int(cash)) if cash.is_integer() else str(cash)
                if "benchmark" in extra_env:
                    benchmark = str(extra_env["benchmark"] or "").strip().upper()
                    if not re.fullmatch(r"[A-Z0-9.^-]{1,20}", benchmark):
                        return Response({"detail": "benchmark must be a valid ticker or index symbol."},
                                        status=status.HTTP_400_BAD_REQUEST)
                    evaluation["benchmark"] = benchmark
                # ADR 0007: every run states its fees and slippage; no defaults.
                from sigmarail_spec.run_costs import RunCostsError, parse_run_costs

                try:
                    run_costs = parse_run_costs(request_payload.get("cost_assumptions"))
                except RunCostsError as exc:
                    return Response({"detail": str(exc), "code": "invalid_costs"},
                                    status=status.HTTP_400_BAD_REQUEST)
                request_payload["cost_assumptions"] = run_costs.to_dict()
                evaluation["run-costs"] = run_costs.to_json()
                diagnostics = v3_document_diagnostics(strategy.spec)
                if diagnostics is not None:
                    return Response(
                        {"detail": "The saved version 3 strategy document is not runnable.",
                         "code": "invalid_strategy_document", "diagnostics": diagnostics},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                v3_run_spec, problem = _v3_run_spec(
                    {"start_date": parsed_start.isoformat(), "end_date": parsed_end.isoformat()},
                    evaluation, run_costs,
                )
                if problem:
                    return Response({"detail": problem, "code": "invalid_run_settings"},
                                    status=status.HTTP_400_BAD_REQUEST)
                try:
                    backtest_reference = WorkspaceBacktestReference.objects.create(
                        tenant=workspace,
                        created_by=request.user,
                        ir_id=ir_id,
                        job_id=job_id,
                        # SigmaRail's runner uses the job ID as its strategy_runs run ID.
                        run_id=job_id,
                        strategy_content_hash=strategy_hash,
                        strategy_snapshot=strategy.spec,
                        # ADR 0036 rule 3: evidence only with a sign-off standing now; fixed for good.
                        **evidence.admission_evidence(workspace, ir_id, strategy_hash),
                        configuration={
                            key: value for key, value in request_payload.items()
                            if key not in {"extra_env", "job_id", "ir_id"}
                        }
                        | {
                            "strategy_title": strategy.title,
                            "strategy_schema_version": strategy.spec_schema_version,
                            "evaluation": evaluation,
                            "v3_run_spec": v3_run_spec,
                        },
                    )
                except IntegrityError:
                    return Response(
                        {"detail": "This backtest job ID is already registered."},
                        status=status.HTTP_409_CONFLICT,
                    )
                # ADR 0051 rule 5: a revision that has run keeps its mask for good.
                stored_screens.run_admitted(ir_id, strategy.spec, strategy_hash)
                # PostgreSQL is the shared control plane for the API, MCP,
                # and Linux worker. Queue here and let the worker claim the
                # pinned strategy; do not fall through to Studio's legacy
                # in-process runner (which has no Docker/LEAN runtime).
                return Response(
                    {
                        "job_id": job_id,
                        "run_id": job_id,
                        "ir_id": ir_id,
                        "status": backtest_reference.status,
                        "start_date": start_date,
                        "end_date": end_date,
                        "strategy_content_hash": strategy_hash,
                        "is_shared": False,
                    },
                    status=status.HTTP_202_ACCEPTED,
                )

            if path == "live/deployments" and isinstance(request_payload, dict):
                ir_id = str(request_payload.get("ir_id") or "").strip()
                deployment_id = str(request_payload.get("deployment_id") or "").strip() or str(uuid.uuid4())
                if ir_id:
                    strategy_reference = _accessible_strategy(workspace, request.user, ir_id)
                    if strategy_reference is None:
                        return Response(
                            {"detail": "Deployment requires a saved strategy version in this workspace."},
                            status=status.HTTP_404_NOT_FOUND,
                        )
                    request_payload["deployment_id"] = deployment_id
                    request_payload["strategy_snapshot"] = approval_run_reference.strategy_snapshot
                    request_payload["strategy_content_hash"] = approval_run_reference.strategy_content_hash
                    try:
                        deployment_reference = WorkspaceDeploymentReference.objects.create(
                            tenant=workspace,
                            created_by=request.user,
                            ir_id=ir_id,
                            deployment_id=deployment_id,
                            strategy_content_hash=approval_run_reference.strategy_content_hash,
                            strategy_snapshot=approval_run_reference.strategy_snapshot,
                            approval_run_id=str(request_payload.get("approval_backtest_run_id") or "").strip(),
                            configuration={
                                key: value for key, value in request_payload.items()
                                if key not in {"deployment_id", "ir_id", "strategy_snapshot"}
                            },
                        )
                        deployment_reference_created = True
                    except IntegrityError:
                        return Response(
                            {"detail": "This deployment ID is already registered."},
                            status=status.HTTP_409_CONFLICT,
                        )
                    forwarded_content = json.dumps(request_payload, separators=(",", ":")).encode("utf-8")
                    if is_v3_strategy(strategy_reference):
                        local_upstream = partial(
                            promotion_gate.register_deployment_response,
                            strategy_reference,
                            approval_run_reference,
                            deployment_id=deployment_id,
                        )

        strategy_match = re.match(r"^/api/backtests/specs/([^/]+)(?:/|$)", request.path_info)
        if strategy_match:
            ir_id = strategy_match.group(1)
            reference = WorkspaceStrategyReference.objects.filter(ir_id=ir_id).first()
            if reference is not None:
                if not reference.synced:
                    return Response(
                        {"detail": "Strategy spec not found."},
                        status=status.HTTP_404_NOT_FOUND,
                    )
                if reference.tenant_id != workspace.id:
                    return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
                if reference.owner_user_id != request.user.id and not reference.is_shared:
                    return Response({"detail": "Strategy spec not found."}, status=status.HTTP_404_NOT_FOUND)
                if reference.is_shared and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                    return Response(
                        {
                            "detail": "Shared strategies are read-only. Fork the strategy before saving changes.",
                            "code": "strategy_shared_read_only",
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
            else:
                return Response(
                    {
                        "detail": "Strategy spec not found in this workspace.",
                    },
                    status=status.HTTP_404_NOT_FOUND,
                )

        headers = {name: value for name in self.request_headers if (value := request.headers.get(name)) is not None}
        try:
            upstream = local_upstream() if local_upstream is not None else dispatch_api_request(
                request.method,
                request.get_full_path().split("?", 1)[0],
                query=request.META.get("QUERY_STRING", ""),
                content=forwarded_content,
                user=request.user,
                session=getattr(request._request, "session", None),
                headers=headers,
            )
        except InProcessDispatchError:
            if broker_account_created and broker_account_reference is not None:
                broker_account_reference.delete()
            return JsonResponse({"detail": "The SigmaRail API handler is unavailable in AppTension."}, status=503)

        if backtest_reference is not None and upstream.status_code >= 400:
            backtest_reference.delete()
        if deployment_reference_created and deployment_reference is not None and upstream.status_code >= 400:
            deployment_reference.delete()
            # A refused registration leaves no record to update below.
            deployment_reference = None
        if broker_account_reference is not None and request.method == "POST" and upstream.status_code >= 400:
            if broker_account_created:
                broker_account_reference.delete()

        response = HttpResponse(content=upstream.content, status=upstream.status_code)
        for header in self.response_headers:
            if value := upstream.headers.get(header):
                response[header] = value

        try:
            response_payload = upstream.json()
        except ValueError:
            response_payload = None
        if upstream.status_code >= 400 and response_payload is None and upstream.content:
            # Product APIs return JSON. Do not forward framework debug pages or
            # other HTML error bodies into the browser, where they become a
            # noisy "Invalid JSON" message and may disclose internal details.
            return JsonResponse(
                {
                    "detail": "SigmaRail API returned a non-JSON error response.",
                    "code": "upstream_non_json",
                    "upstream_status": upstream.status_code,
                },
                status=upstream.status_code,
            )
        if not isinstance(response_payload, dict):
            return response

        if path == "live/accounts" and method == "GET":
            accounts = {
                item.profile_id: item
                for item in WorkspaceBrokerAccountReference.objects.filter(tenant=workspace)
            }
            profiles = response_payload.get("profiles")
            if isinstance(profiles, list):
                visible_profiles = []
                for profile in profiles:
                    if not isinstance(profile, dict):
                        continue
                    reference = accounts.get(str(profile.get("id") or ""))
                    if reference is None:
                        continue
                    if not reference.provider:
                        _save_broker_account_metadata(reference, profile, overwrite=True)
                    visible_profiles.append(_serialize_workspace_broker_account(profile, reference))
                response_payload["profiles"] = visible_profiles
                response_payload["count"] = len(visible_profiles)

        if path == "live/brokerages" and method == "GET":
            brokerages = response_payload.get("brokerages")
            if isinstance(brokerages, list):
                paper_brokerages = []
                for item in brokerages:
                    if not isinstance(item, dict):
                        continue
                    environments = item.get("environments")
                    if not isinstance(environments, dict) or "paper" not in environments:
                        continue
                    paper_brokerages.append({**item, "environments": {"paper": environments["paper"]}})
                response_payload["brokerages"] = paper_brokerages

        if path == "live/accounts" and request.method == "POST" and upstream.status_code < 400:
            actual_id = str(response_payload.get("id") or "").strip()
            if broker_account_reference is None or actual_id != broker_account_reference.profile_id:
                if broker_account_created and broker_account_reference is not None:
                    broker_account_reference.delete()
                return JsonResponse({"detail": "SigmaRail API returned an invalid broker profile ID."}, status=502)
            account_metadata = dict(request_payload or {})
            account_metadata.update(response_payload)
            _save_broker_account_metadata(broker_account_reference, account_metadata, overwrite=True)

        if broker_account_match and request.method == "PATCH" and upstream.status_code < 400:
            if broker_account_reference is not None and isinstance(request.data, dict):
                _save_broker_account_metadata(broker_account_reference, request.data, overwrite=True)

        if broker_account_match and request.method == "DELETE" and upstream.status_code < 400:
            if broker_account_reference is not None:
                broker_account_reference.delete()

        if backtest_reference is not None and isinstance(response_payload, dict):
            actual_job_id = str(response_payload.get("job_id") or backtest_reference.job_id).strip()
            if actual_job_id != backtest_reference.job_id:
                backtest_reference.job_id = actual_job_id
                backtest_reference.run_id = actual_job_id
                backtest_reference.save(update_fields=["job_id", "run_id", "updated_at"])
            response_payload["is_shared"] = False

        if deployment_reference is not None and path == "live/local-runtime" and isinstance(response_payload, dict):
            deployment = response_payload.get("deployment")
            actual_deployment_id = str(
                deployment.get("deployment_id") or deployment_reference.deployment_id
            ).strip() if isinstance(deployment, dict) else deployment_reference.deployment_id
            if actual_deployment_id != deployment_reference.deployment_id:
                deployment_reference.deployment_id = actual_deployment_id
                deployment_reference.save(update_fields=["deployment_id", "updated_at"])
            if isinstance(deployment, dict):
                deployment_reference.status = str(deployment.get("status") or deployment_reference.status)[:24]
                if deployment_reference.status in {"stopped", "failed", "cancelled"}:
                    deployment_reference.stopped_at = timezone.now()
                deployment_reference.save(update_fields=["deployment_id", "status", "stopped_at", "updated_at"])
                deployment["is_shared"] = False

        if deployment_reference is not None and path != "live/local-runtime" and isinstance(response_payload, dict):
            actual_deployment_id = str(
                response_payload.get("deployment_id") or deployment_reference.deployment_id
            ).strip()
            if actual_deployment_id != deployment_reference.deployment_id:
                deployment_reference.deployment_id = actual_deployment_id
            response_status = str(response_payload.get("status") or deployment_reference.status)[:24]
            deployment_reference.status = response_status
            deployment_reference.save(update_fields=["deployment_id", "status", "updated_at"])
            response_payload["is_shared"] = False

        if path == "backtests/optimize" and request.method == "POST" and upstream.status_code < 400:
            session_id = str(response_payload.get("session_id") or "").strip()
            base_ir_id = str(response_payload.get("base_ir_id") or "").strip()
            if session_id and base_ir_id:
                base_strategy = WorkspaceStrategyReference.objects.filter(
                    tenant=workspace, ir_id=base_ir_id
                ).first()
                optimizer_reference, _ = WorkspaceOptimizerReference.objects.get_or_create(
                    session_id=session_id,
                    defaults={
                        "tenant": workspace,
                        "created_by": request.user,
                        "base_ir_id": base_ir_id,
                        "base_strategy_content_hash": (
                            optimizer_snapshot[1] if optimizer_snapshot
                            else base_strategy.content_hash if base_strategy else ""
                        ),
                        "strategy_snapshot": optimizer_snapshot[0] if optimizer_snapshot else None,
                        "configuration": request_payload if isinstance(request_payload, dict) else {},
                        "status": str(response_payload.get("status") or "running")[:24],
                    },
                )
                response_payload["is_shared"] = optimizer_reference.tenant_id != workspace.id
            optimizer_jobs = response_payload.get("jobs") if isinstance(response_payload, dict) else None
            if isinstance(optimizer_jobs, list):
                for job in optimizer_jobs:
                    if not isinstance(job, dict):
                        continue
                    job_id = str(job.get("job_id") or "").strip()
                    ir_id = str(job.get("ir_id") or "").strip()
                    if not job_id or not ir_id:
                        continue
                    strategy_reference, _ = WorkspaceStrategyReference.objects.get_or_create(
                        ir_id=ir_id,
                        defaults={
                            "tenant": workspace,
                            "is_shared": True,
                            "synced": True,
                        },
                    )
                    # An optimization candidate is exploratory (ADR 0036 rule 4): the field's default.
                    job_reference, _ = WorkspaceBacktestReference.objects.get_or_create(
                        job_id=job_id,
                        defaults={
                            "tenant": workspace,
                            "created_by": request.user,
                            "ir_id": ir_id,
                            "run_id": job_id,
                        },
                    )
                    job["is_shared"] = (
                        strategy_reference.tenant_id != workspace.id or job_reference.tenant_id != workspace.id
                    )

        if record_reference is not None and isinstance(response_payload, dict):
            response_payload["is_shared"] = False

        if optimizer_reference is not None and isinstance(response_payload, dict):
            response_payload["is_shared"] = False
        if deployment_match and isinstance(response_payload, dict):
            response_payload["is_shared"] = False

        if method == "GET" and path in {"backtests/jobs", "backtests/runs"}:
            list_key = "jobs" if path == "backtests/jobs" else "runs"
            records = response_payload.get(list_key)
            if isinstance(records, list):
                identifiers = [
                    str((record or {}).get("job_id") or (record or {}).get("run_id") or "")
                    for record in records
                    if isinstance(record, dict)
                ]
                owner_refs = WorkspaceBacktestReference.objects.filter(
                    Q(job_id__in=identifiers) | Q(run_id__in=identifiers)
                )
                owners = {}
                for ref in owner_refs:
                    owners[ref.job_id] = ref
                    if ref.run_id:
                        owners[ref.run_id] = ref
                visible = []
                for record in records:
                    if not isinstance(record, dict):
                        continue
                    item = dict(record)
                    identifier = str(item.get("job_id") or item.get("run_id") or "")
                    owner = owners.get(identifier)
                    if owner is None or owner.tenant_id != workspace.id:
                        continue
                    item["is_shared"] = False
                    visible.append(item)
                response_payload[list_key] = visible
                response_payload["count"] = len(visible)
                response = HttpResponse(
                    content=json.dumps(response_payload, default=str).encode("utf-8"),
                    status=upstream.status_code,
                    content_type="application/json",
                )

        if method == "GET" and path == "backtests/optimize/sessions":
            sessions = response_payload.get("sessions")
            if isinstance(sessions, list):
                session_ids = [str(item.get("session_id") or "") for item in sessions if isinstance(item, dict)]
                owners = {
                    item.session_id: item
                    for item in WorkspaceOptimizerReference.objects.filter(session_id__in=session_ids)
                }
                visible_sessions = []
                for session in sessions:
                    if not isinstance(session, dict):
                        continue
                    item = dict(session)
                    owner = owners.get(str(item.get("session_id") or ""))
                    if owner is None or owner.tenant_id != workspace.id:
                        continue
                    item["is_shared"] = False
                    visible_sessions.append(item)
                response_payload["sessions"] = visible_sessions
                response_payload["count"] = len(visible_sessions)

        if method == "GET" and path == "live/deployments":
            deployments = response_payload.get("deployments")
            if isinstance(deployments, list):
                deployment_ids = [
                    str(item.get("deployment_id") or "") for item in deployments if isinstance(item, dict)
                ]
                owners = {
                    item.deployment_id: item
                    for item in WorkspaceDeploymentReference.objects.filter(deployment_id__in=deployment_ids)
                }
                visible_deployments = []
                for deployment in deployments:
                    if not isinstance(deployment, dict):
                        continue
                    item = dict(deployment)
                    owner = owners.get(str(item.get("deployment_id") or ""))
                    if owner is None or owner.tenant_id != workspace.id:
                        continue
                    item["is_shared"] = False
                    visible_deployments.append(item)
                response_payload["deployments"] = visible_deployments
                response_payload["count"] = len(visible_deployments)

        if method == "GET" and path == "live/local-runtime":
            response_payload["remote_start_supported"] = False
            response_payload["remote_stop_supported"] = bool(response_payload.get("enabled"))
            response_payload["remote_liquidation_supported"] = False
            owned_ids = set(
                WorkspaceDeploymentReference.objects.filter(tenant=workspace).values_list("deployment_id", flat=True)
            )
            deployments = response_payload.get("deployments")
            if isinstance(deployments, list):
                visible = [
                    item
                    for item in deployments
                    if isinstance(item, dict)
                    and item.get("mode") == "paper"
                    and str(item.get("deployment_id") or "") in owned_ids
                ]
                response_payload["deployments"] = visible
                response_payload["active_count"] = sum(
                    1 for item in visible if item.get("status") in {"starting", "stopping", "running"}
                )
                response_payload["status"] = visible[0].get("status", "idle") if visible else "idle"
                deployment = response_payload.get("deployment")
                selected_id = str(deployment.get("deployment_id") or "") if isinstance(deployment, dict) else ""
                response_payload["deployment"] = next(
                    (item for item in visible if str(item.get("deployment_id") or "") == selected_id),
                    visible[0] if visible else None,
                )

        response = HttpResponse(
            content=json.dumps(response_payload, default=str).encode("utf-8"),
            status=upstream.status_code,
            content_type="application/json",
        )
        for header in self.response_headers:
            if value := upstream.headers.get(header):
                response[header] = value

        return response
