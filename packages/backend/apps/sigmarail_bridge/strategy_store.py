"""Save and edit version 3 strategy documents (strategy-editing design, section 4.2).

REST and GraphQL both call this module directly, so the save's source is an argument set by
the caller's code path, never a header a client could set. Implements ADR 0025 (version 3
only), ADR 0026 (one document, a base hash on every save, operations by rule ID, a history)
and ADR 0027 (a save needs a valid outline; anything else is a diagnostic).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timezone
from typing import Any

from django.db import IntegrityError, transaction

from .models import StrategyRevision, WorkspaceStrategyReference

V3_KIND = "sigmarail.strategy"
V3_VERSION = 3
SOURCES = frozenset(code for code, _ in StrategyRevision.SOURCES)
# Optional descriptive fields a save may also set; they don't affect the content hash.
METADATA_FIELDS = ("notes", "category", "tags", "is_template", "compiler_version", "changelog_notes",
                   "parent_ir_id", "parent_content_hash")


class StoreError(Exception):
    """A refused save or edit: ``code`` and ``message`` for the client, ``status`` for HTTP."""

    def __init__(self, code: str, message: str, status: int, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "detail": self.message, **self.extra}


@dataclass(frozen=True)
class StoreResult:
    reference: WorkspaceStrategyReference
    created: bool
    written: bool
    diagnostics: list[dict[str, Any]]
    rules: dict[str, str]
    requirements: list[dict[str, Any]]
    touched: tuple[str, ...] | None = None

    @property
    def runnable(self) -> bool:
        return not self.diagnostics

    def as_dict(self) -> dict[str, Any]:
        out = {
            "ir_id": self.reference.ir_id,
            "ir_content_hash": self.reference.content_hash,
            "diagnostics": self.diagnostics,
            "runnable": self.runnable,
            "rules": self.rules,
            "requirements": self.requirements,
            "last_saved": last_saved(self.reference),
        }
        if self.touched is not None:
            out["touched"] = list(self.touched)
        return out


def content_hash(document: Any) -> str:
    """SHA-256 hex of the document's canonical JSON (sorted keys, compact separators)."""
    return hashlib.sha256(json.dumps(document, separators=(",", ":"), sort_keys=True).encode("utf-8")).hexdigest()


def whole_numbers(value: Any) -> Any:
    """The document with each whole float written as an int (4.0 becomes 4), keys in their order.

    JSON clients (Studio, SigmaRail MCP) can't tell 4.0 from 4 and send 4, so a save stores that
    one form whatever the client, and a document hashes the same however it was saved (#828).
    """
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: whole_numbers(item) for key, item in value.items()}
    if isinstance(value, list):
        return [whole_numbers(item) for item in value]
    return value


def is_v3_document(document: Any) -> bool:
    return isinstance(document, dict) and document.get("kind") == V3_KIND and document.get("version") == V3_VERSION


def is_v3_reference(reference: WorkspaceStrategyReference) -> bool:
    return (reference.spec_schema_version or 1) == V3_VERSION and is_v3_document(reference.spec)


def _diagnostic_dicts(diagnostics) -> list[dict[str, Any]]:
    return [{"code": d.code, "path": d.path, "message": d.message, **({"rule_id": d.rule_id} if d.rule_id else {})}
            for d in diagnostics]


def document_diagnostics(document: Any) -> list[dict[str, Any]]:
    """Every problem with a version 3 document, located by rule ID; empty means it can run."""
    if not isinstance(document, dict):
        return [{"code": "invalid_shape", "path": "$", "message": "a strategy document must be a JSON object"}]
    if not is_v3_document(document):
        return [{"code": "unsupported_version", "path": "$",
                 "message": f"a version 3 document has kind {V3_KIND!r} and version 3"}]
    from sigmarail_spec.edits import diagnose

    return _diagnostic_dicts(diagnose(document))


def validate_document(document: Any) -> dict[str, Any]:
    """Validate without saving (ADR 0038): Save's diagnostics, ``runnable``, requirements (ADR 0086),
    and rule and expression descriptions. Shared by Studio's validate endpoint and the MCP's validate query."""
    diagnostics = document_diagnostics(document)
    describable = is_v3_document(document) and not any(d["code"] == "invalid_outline" for d in diagnostics)
    return {
        "diagnostics": diagnostics,
        "runnable": not diagnostics,
        "rules": describe_rules(document) if describable else {},
        "expressions": describe_expressions(document) if describable else {},
        "requirements": document_requirements(document) if describable else [],
    }


def describe_rules(document: dict[str, Any]) -> dict[str, str]:
    from sigmarail_spec.edits import describe_rules as describe

    return describe(document)


def describe_expressions(document: dict[str, Any]) -> dict[str, str]:
    from sigmarail_spec.edits import describe_expressions as describe

    return describe(document)


def document_requirements(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Whether the document meets each coverage requirement; never part of ``runnable`` (ADR 0086 rule 3)."""
    from sigmarail_spec.edits import requirements

    return requirements(document)


def last_saved(reference: WorkspaceStrategyReference) -> dict[str, Any] | None:
    """Who saved the strategy last, from where and when; None before its first revision."""
    revision = reference.revisions.select_related("user").order_by("-created_at").first()
    if revision is None:
        return None
    user = revision.user
    return {
        "source": revision.source,
        "user": {"id": str(user.pk), "email": user.email} if user is not None else None,
        "at": revision.created_at.isoformat(),
        "content_hash": revision.content_hash,
    }


def first_saved(versions: Iterable[tuple[WorkspaceStrategyReference | None, str]]) -> dict[tuple[Any, str], str]:
    """When each (strategy, content hash) was first saved, in UTC ISO 8601 (ADR 0026 rule 7).

    One grouped query for all of them: the earliest history entry of that strategy record with
    that hash. Looked up by the strategy record the caller resolved, never by ``ir_id`` or hash
    alone, so another workspace's history is never read. A version with no entry is left out:
    its caller serves null, never another time. Keys are ``(strategy.pk, content_hash)``.
    """
    from django.db.models import Min

    pairs = {(strategy.pk, h) for strategy, h in versions if strategy is not None and h}
    if not pairs:
        return {}
    rows = (StrategyRevision.objects
            .filter(strategy_id__in={pk for pk, _ in pairs}, content_hash__in={h for _, h in pairs})
            .values("strategy_id", "content_hash").annotate(first=Min("created_at")))
    return {(row["strategy_id"], row["content_hash"]): row["first"].astimezone(timezone.utc).isoformat()
            for row in rows if (row["strategy_id"], row["content_hash"]) in pairs}


def _check_source(source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown save source {source!r}")


def _check_identity(ir_id: str, title: str | None) -> None:
    if not ir_id or "/" in ir_id or len(ir_id) > 255:
        raise StoreError("invalid_request", "ir_id is required, has at most 255 characters and cannot contain slashes.",
                         400)
    if title is not None and not title:
        raise StoreError("invalid_request", "title is required", 400)


def _locked(ir_id: str) -> WorkspaceStrategyReference | None:
    return WorkspaceStrategyReference.objects.select_for_update().filter(ir_id=ir_id).first()


def _check_access(reference: WorkspaceStrategyReference, workspace, user) -> None:
    """The ownership and shared read-only rules the save view has always applied."""
    if reference.tenant_id != workspace.id:
        raise StoreError("conflict", "This strategy ID is already owned by another workspace.", 409)
    if reference.owner_user_id != user.id and not reference.is_shared:
        raise StoreError("not_found", "Strategy spec not found.", 404)
    if reference.is_shared:
        raise StoreError("strategy_shared_read_only",
                         "Shared strategies are read-only. Fork the strategy to save your own copy.", 403)
    if not is_v3_reference(reference):
        # ADR 0025 rule 3: stored schema 2 strategies are read-only history.
        raise StoreError("legacy_read_only",
                         "This is a legacy (schema 2) strategy, which is read-only. Save a new version 3 strategy "
                         "under a new ID instead.", 409)


def current_hash(reference: WorkspaceStrategyReference) -> str:
    """The stored hash, or for an older row saved without one, the hash clients are shown."""
    return reference.content_hash or content_hash(reference.spec or {})


def _check_hash(reference: WorkspaceStrategyReference, expected_hash: str) -> None:
    current = current_hash(reference)
    if not expected_hash:
        raise StoreError("hash_required", "Saving an existing strategy requires expected_hash, the content hash "
                         "this save replaces.", 409, current_hash=current)
    if expected_hash != current:
        raise StoreError("conflict", "The strategy changed since it was read; re-read it and apply the change "
                         "again.", 409, current_hash=current)


def _write(reference: WorkspaceStrategyReference, *, created: bool, workspace, user, title: str,
           document: dict[str, Any], source: str, operations: list | None,
           metadata: dict[str, Any]) -> tuple[bool, WorkspaceStrategyReference]:
    """Steps 5–7: write the row and a revision unless nothing changed. Returns (written, reference)."""
    document = whole_numbers(document)
    new_hash = content_hash(document)
    changed = created or new_hash != current_hash(reference) or title != reference.title
    meta_changed = any(getattr(reference, k) != v for k, v in metadata.items())
    if not changed and not meta_changed:
        return False, reference
    reference.title = title
    reference.spec = document
    reference.pipeline_document = None
    reference.spec_schema_version = V3_VERSION
    reference.content_hash = new_hash
    reference.mutation_type = "init" if created else "edit"
    for key, value in metadata.items():
        setattr(reference, key, value)
    reference.is_shared = False
    reference.synced = True
    reference.save()
    if changed:
        StrategyRevision.objects.create(
            strategy=reference, tenant=workspace, content_hash=new_hash, title=title, document=document,
            source=source, user=user, operations=operations,
        )
    return True, reference


def _clean_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in (metadata or {}).items():
        if key not in METADATA_FIELDS or value is None:
            continue
        if key == "tags":
            out[key] = [str(t) for t in value] if isinstance(value, list) else []
        elif key == "is_template":
            out[key] = bool(value)
        else:
            out[key] = str(value).strip() if key in {"category"} else str(value)
    return out


def save_document(workspace, user, ir_id: str, title: str, document: Any, expected_hash: str | None,
                  source: str, operations: list | None = None, metadata: dict[str, Any] | None = None) -> StoreResult:
    """Save a whole version 3 document (design section 4.2, steps 1–8)."""
    from sigmarail_spec.edits import check_outline

    _check_source(source)
    ir_id, title, expected_hash = str(ir_id or "").strip(), str(title or "").strip(), str(expected_hash or "").strip()
    _check_identity(ir_id, title)
    if isinstance(document, dict) and not is_v3_document(document):
        raise StoreError("unsupported_version", "Only version 3 strategy documents ({kind: sigmarail.strategy, "
                         "version: 3}) can be saved (ADR 0025).", 400)
    outline = check_outline(document)
    if outline:
        raise StoreError("invalid_outline", f"The document can't be saved: {outline[0].path}: {outline[0].message}",
                         400, diagnostics=_diagnostic_dicts(outline))
    clean = _clean_metadata(metadata)
    try:
        with transaction.atomic():
            reference = _locked(ir_id)
            created = reference is None
            if created:
                if expected_hash:
                    raise StoreError("conflict", "No strategy has this ID, so expected_hash must be empty.", 409,
                                     current_hash=None)
                reference = WorkspaceStrategyReference(tenant=workspace, created_by=user, owner_user=user, ir_id=ir_id)
            else:
                _check_access(reference, workspace, user)
                _check_hash(reference, expected_hash)
            previous = (None, "") if created else (reference.spec, current_hash(reference))
            written, reference = _write(reference, created=created, workspace=workspace, user=user, title=title,
                                        document=document, source=source, operations=operations, metadata=clean)
    except IntegrityError as exc:
        # Another request created the same ID between our read and our insert.
        existing = WorkspaceStrategyReference.objects.filter(ir_id=ir_id).first()
        if existing is None:
            raise
        same_workspace = existing.tenant_id == workspace.id
        raise StoreError("conflict", "A strategy with this ID was just created; re-read it and save again.", 409,
                         current_hash=current_hash(existing) if same_workspace else None) from exc
    if written:
        _register_revision(reference, *previous)
    return StoreResult(reference, created, written, document_diagnostics(document), describe_rules(document),
                       document_requirements(document))


def edit_document(workspace, user, ir_id: str, expected_hash: str | None, operations: Any,
                  source: str) -> StoreResult:
    """Apply edit operations to the stored document in one transaction (design section 4.2)."""
    from sigmarail_spec.edits import EditError, apply

    _check_source(source)
    ir_id, expected_hash = str(ir_id or "").strip(), str(expected_hash or "").strip()
    _check_identity(ir_id, None)
    if not isinstance(operations, list) or not operations:
        raise StoreError("invalid_edit", "operations must be a non-empty list", 400, index=None)
    with transaction.atomic():
        reference = _locked(ir_id)
        if reference is None:
            raise StoreError("not_found", "Strategy spec not found.", 404)
        _check_access(reference, workspace, user)
        _check_hash(reference, expected_hash)
        try:
            result = apply(reference.spec, operations)
        except EditError as exc:
            raise StoreError("invalid_edit", exc.message, 400, index=exc.index, reason=exc.code) from exc
        previous = (reference.spec, current_hash(reference))
        written, reference = _write(reference, created=False, workspace=workspace, user=user, title=reference.title,
                                    document=result.document, source=source, operations=operations, metadata={})
    if written:
        _register_revision(reference, *previous)
    document = reference.spec
    return StoreResult(reference, False, written, document_diagnostics(document), describe_rules(document),
                       document_requirements(document), touched=tuple(sorted(result.touched)))


def _register_revision(reference: WorkspaceStrategyReference, previous_document: Any, previous_hash: str) -> None:
    """After the save commits: the new current revision's mask is registered and the previous
    revision's reference released (ADR 0051 rule 5). Never fails the save."""
    from .stored_screens import revision_saved

    revision_saved(reference.ir_id, reference.spec, reference.content_hash, previous_document, previous_hash)
