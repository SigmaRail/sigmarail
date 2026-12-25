"""Save, edit and try edits on version 3 strategy documents (strategy-editing design, section 4.2).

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
TITLE_MAX_LENGTH = WorkspaceStrategyReference._meta.get_field("title").max_length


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


def _locked(ir_id: str, **where: Any) -> WorkspaceStrategyReference | None:
    return WorkspaceStrategyReference.objects.select_for_update().filter(ir_id=ir_id, **where).first()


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


def _apply_checked(reference: WorkspaceStrategyReference | None, workspace, user, expected_hash: str,
                   operations: Any):
    """The edit's checks in the edit's order, then the operations applied to a copy. The edit and
    the trial both call this and neither has its own copy, so a trial that passes is an edit that
    would pass unless the strategy's document changes in between (#1480)."""
    _check_operations(operations)
    if reference is None:
        raise StoreError("not_found", "Strategy spec not found.", 404)
    _check_access(reference, workspace, user)
    _check_hash(reference, expected_hash)
    result = _apply(reference.spec, operations)
    name = result.document["name"]
    if name != reference.spec["name"] and len(name.strip()) > TITLE_MAX_LENGTH:
        raise StoreError("invalid_request", f"A strategy name longer than {TITLE_MAX_LENGTH} characters can't be "
                         "saved, and one longer than 200 can't be backtested. Shorten it to 200 or fewer and send the "
                         "change again.", 400)
    return result


def _title_after(reference: WorkspaceStrategyReference, document: dict[str, Any]) -> str:
    """The title an edit stores: the document's name when the edit changed it, without spaces around
    it as in a whole save, else the stored title, which a whole save may have set to
    something else. A blank name is no title, so it leaves the stored one (#1513)."""
    if document["name"] == reference.spec["name"]:
        return reference.title
    return document["name"].strip() or reference.title


def _check_operations(operations: Any) -> None:
    if not isinstance(operations, list) or not operations:
        raise StoreError("invalid_edit", "operations must be a non-empty list", 400, index=None)


def _apply(document: dict[str, Any], operations: list):
    from sigmarail_spec.edits import EditError, apply

    try:
        return apply(document, operations)
    except EditError as exc:
        raise StoreError("invalid_edit", exc.message, 400, index=exc.index, reason=exc.code) from exc


def edit_document(workspace, user, ir_id: str, expected_hash: str | None, operations: Any,
                  source: str) -> StoreResult:
    """Apply edit operations to the stored document in one transaction (design section 4.2)."""
    _check_source(source)
    ir_id, expected_hash = str(ir_id or "").strip(), str(expected_hash or "").strip()
    _check_identity(ir_id, None)
    _check_operations(operations)
    with transaction.atomic():
        reference = _locked(ir_id, tenant=workspace)  # in the caller's workspace, as the trial looks it up
        result = _apply_checked(reference, workspace, user, expected_hash, operations)
        previous = (reference.spec, current_hash(reference))
        written, reference = _write(reference, created=False, workspace=workspace, user=user,
                                    title=_title_after(reference, result.document), document=result.document,
                                    source=source, operations=operations, metadata={})
    if written:
        _register_revision(reference, *previous)
    document = reference.spec
    return StoreResult(reference, False, written, document_diagnostics(document), describe_rules(document),
                       document_requirements(document), touched=tuple(sorted(result.touched)))


# The edit's refusals that speak of saving, said for a trial. The codes are the edit's.
_TRIAL_TEXT = {
    "hash_required": "The trial was not run, because trying operations on a saved strategy needs expectedHash. "
                     "Send the ir_content_hash that GetSigmaRailSavedStrategy returns.",
    "strategy_shared_read_only": "The trial was not run, because a shared strategy can't be edited. To try the "
                                 "change, send the strategy's document as document; to keep the result, save it "
                                 "under a new irId with SaveSigmaRailStrategy.",
    "legacy_read_only": "The trial was not run, because this strategy is in the older format and only version 3 "
                        "strategies can be tried. It can still be read with GetSigmaRailSavedStrategy.",
}


def try_edit(workspace, user, operations: Any, ir_id: str | None = None, expected_hash: str | None = None,
             document: Any = None, include_document: bool = False) -> dict[str, Any]:
    """Apply edit operations without saving and say what would change (#1480).

    Reads only: no lock, no row, no history entry. The base is a saved strategy (``ir_id`` with
    ``expected_hash``) or a ``document`` the caller holds, never both.
    """
    from sigmarail_spec.edits import check_outline, describe_changes

    ir_id, expected_hash = str(ir_id or "").strip(), str(expected_hash or "").strip()
    if document is not None and expected_hash and not ir_id:
        raise StoreError("invalid_request", "The trial was not run, because expectedHash was sent with document. A "
                         "document is compared with no saved strategy, so there is no hash to check. Send document "
                         "alone, or send irId with expectedHash to try a saved strategy.", 400)
    if (document is None) == (not ir_id):
        raise StoreError("invalid_request", "The trial was not run, because it needs exactly one strategy to start "
                         "from. Send irId with expectedHash for a saved strategy, or document for one that isn't "
                         "saved, and not both.", 400)
    if document is None:
        _check_identity(ir_id, None)
        # A strategy in another workspace reads as no strategy, as it does to the read query.
        reference = WorkspaceStrategyReference.objects.filter(ir_id=ir_id, tenant=workspace).first()
        try:
            result = _apply_checked(reference, workspace, user, expected_hash, operations)
        except StoreError as exc:
            if exc.code in _TRIAL_TEXT:
                raise StoreError(exc.code, _TRIAL_TEXT[exc.code], exc.status, **exc.extra) from exc
            raise
        # Compared as a save would store it, so a stored 80.0 an edit would write as 80 is no change
        # to list. The hash stays the stored one, because that is what the edit checks against.
        base, base_hash = whole_numbers(reference.spec), current_hash(reference)
    else:
        if isinstance(document, dict) and not is_v3_document(document):
            raise StoreError("unsupported_version", "The trial was not run, because this document is not a version 3 "
                             "strategy and only version 3 strategies can be tried. Send a document with kind "
                             "sigmarail.strategy and version 3.", 400)
        outline = check_outline(document)
        if outline:
            raise StoreError("invalid_outline", "The trial was not run, because the document can't be read as a "
                             f"strategy: {outline[0].path}: {outline[0].message}. Correct the document and send it "
                             "again.", 400, diagnostics=_diagnostic_dicts(outline))
        _check_operations(operations)
        result = _apply(document, operations)
        base, base_hash = whole_numbers(document), None  # as a save would store it, so 4.0 to 4 is no change
    after = whole_numbers(result.document)  # what a save would store (#828), so the hashes agree
    changes = [{**change, "operation_indexes": list(result.changed_by.get(change["item"], ()))}
               for change in describe_changes(base, after)]
    out = {
        "ok": True,
        "saved": False,
        "name": base.get("name"),
        "base_hash": base_hash,
        "after_hash": content_hash(after),
        "operations": operations,
        "changes": changes,
        "checks_before": _checks(base),
        "checks_after": _checks(after),
    }
    if include_document:
        out["document"] = after
    return out


def _checks(document: dict[str, Any]) -> dict[str, Any]:
    """What Validate returns for the document, each requirement with its served text beside it."""
    from sigmarail_spec.requirements import REQUIREMENTS

    text = {requirement.id: requirement.text for requirement in REQUIREMENTS}
    checked = validate_document(document)
    return {
        "runnable": checked["runnable"],
        "diagnostics": checked["diagnostics"],
        "requirements": [{**requirement, "text": text[requirement["id"]]} for requirement in checked["requirements"]],
    }


def _register_revision(reference: WorkspaceStrategyReference, previous_document: Any, previous_hash: str) -> None:
    """After the save commits: the new current revision's mask is registered and the previous
    revision's reference released (ADR 0051 rule 5). Never fails the save."""
    from .stored_screens import revision_saved

    revision_saved(reference.ir_id, reference.spec, reference.content_hash, previous_document, previous_hash)
