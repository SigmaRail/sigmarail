"""Risk sign-offs, Validator decisions and owner overrides on a strategy version (#904).

ADR 0036 and 0037, one service function per operation (ADR 0029). A version is a strategy's
``ir_id`` and content hash. Every record is append-only. A run's evidence status is fixed when it
is admitted (:func:`admission_evidence`); the promotion gate reads these records through
``promotion_records.load``. Nothing here promotes: creating the paper deployment, a person's step,
is the promotion (0037 rule 3).

Results are ``{"ok": True, ...}`` or ``{"ok": False, "code", "message"}``.
"""

from __future__ import annotations

import json
from typing import Any

from django.db import transaction

from apps.multitenancy.constants import TenantUserRole
from apps.multitenancy.models import TenantMembership

from . import strategy_store
from .models import (
    RiskSignOff,
    StrategyRevision,
    ValidatorDecision,
    ValidatorOverride,
    WorkspaceBacktestReference,
)

TEXT_LIMIT = 5000
LABEL_LIMIT = 200
LIMITS_BYTES = 16000


def _refused(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "code": code, "message": message}


def _text(value, name: str, limit: int = TEXT_LIMIT) -> tuple[str, dict | None]:
    text = str(value or "").strip()
    if not text or len(text) > limit:
        return text, _refused("invalid_input", f"{name} must contain 1 to {limit} characters.")
    return text, None


def _version_document(tenant, user, ir_id: str, content_hash: str):
    """The saved document of ``ir_id`` at ``content_hash``, or a refusal (ADR 0036 rule 1)."""
    from .deployments import _accessible_strategy

    strategy = _accessible_strategy(tenant, user, str(ir_id or "").strip())
    if strategy is None:
        return None, _refused("not_found", "No version 3 strategy with that irId that you may use in this workspace.")
    content_hash = str(content_hash or "").strip()
    if content_hash == strategy.content_hash:
        return strategy, strategy.spec
    revision = StrategyRevision.objects.filter(strategy=strategy, content_hash=content_hash).first()
    if revision is None:
        return None, _refused("version_not_found",
                              "contentHash is not a saved revision of this strategy (ADR 0036 rule 1).")
    return strategy, revision.document


def _recorded_by(user) -> str | None:
    """Who recorded a record, as Studio shows it (#934): the member's name, else their email."""
    if user is None:
        return None
    profile = getattr(user, "profile", None)  # a missing profile raises an AttributeError
    name = f"{profile.first_name} {profile.last_name}".strip() if profile is not None else ""
    return name or user.email


def _sign_off_fields(row: RiskSignOff) -> dict[str, Any]:
    withdrawal = getattr(row, "withdrawal", None) if not row.withdraws_id else None
    return {
        "sign_off_id": str(row.id),
        "ir_id": row.ir_id,
        "content_hash": row.content_hash,
        "role": row.role,
        "label": row.label,
        "limits": row.limits,
        "rationale": row.rationale,
        "user_id": str(row.user_id) if row.user_id else None,
        "recorded_by": _recorded_by(row.user),
        "recorded_at": row.created_at.isoformat(),
        "withdrawn": withdrawal is not None,
        "withdrawal": None if withdrawal is None else {
            "withdrawal_id": str(withdrawal.id), "reason": withdrawal.rationale, "label": withdrawal.label,
            "user_id": str(withdrawal.user_id) if withdrawal.user_id else None,
            "recorded_by": _recorded_by(withdrawal.user), "recorded_at": withdrawal.created_at.isoformat(),
        },
    }


def _decision_fields(row: ValidatorDecision) -> dict[str, Any]:
    return {
        "decision_id": str(row.id),
        "ir_id": row.ir_id,
        "content_hash": row.content_hash,
        "decision": row.decision,
        "run_ids": row.run_ids,
        "reasons": row.reasons,
        "rationale": row.rationale,
        "role": row.role,
        "label": row.label,
        "user_id": str(row.user_id) if row.user_id else None,
        "recorded_by": _recorded_by(row.user),
        "recorded_at": row.created_at.isoformat(),
        "overrides": [_override_fields(o) for o in row.overrides.all()],
    }


def _override_fields(row: ValidatorOverride) -> dict[str, Any]:
    return {"override_id": str(row.id), "rejection_id": str(row.rejection_id), "reason": row.reason,
            "user_id": str(row.user_id) if row.user_id else None, "recorded_by": _recorded_by(row.user),
            "recorded_at": row.created_at.isoformat()}


def standing_sign_off(tenant, ir_id: str, content_hash: str) -> RiskSignOff | None:
    """The latest sign-off on the version that has no withdrawal (ADR 0036 rule 3)."""
    return (RiskSignOff.objects.filter(tenant=tenant, ir_id=ir_id, content_hash=content_hash,
                                       withdraws__isnull=True, withdrawal__isnull=True)
            .order_by("-created_at").first())


def standing_decision(tenant, ir_id: str, content_hash: str) -> ValidatorDecision | None:
    """The Validator decision that stands on the version (ADR 0037 rule 2, amended by #936)."""
    return _standing(ValidatorDecision.objects.filter(tenant=tenant, ir_id=ir_id, content_hash=content_hash)
                     .order_by("-created_at").prefetch_related("overrides"))


def _standing(decisions) -> ValidatorDecision | None:
    """Of one version's decisions, newest first: its latest rejection that no owner override
    names, which stands even over a later accept (#936); otherwise its latest decision."""
    decisions = list(decisions)
    standing = next((d for d in decisions if d.decision == "reject" and not d.overrides.all()), None)
    return standing or (decisions[0] if decisions else None)


def validator_verdict(standing: ValidatorDecision | None) -> tuple[bool, bool, bool]:
    """``(rejection_stands, accepted, overridden)`` of a version's :func:`standing_decision`. Paper
    needs the Validator's accept on the run's exact irId and hash, or an owner override of its
    rejection (owner, 2026-12-11; 0037 rule 4); a rejection no override names stands over any
    accept. ``overridden`` says the version is accepted through the owner's override, so the
    gate's checklist can say which happened (#963 review)."""
    if standing is None:
        return False, False, False
    if standing.decision == "reject":
        overridden = bool(standing.overrides.all())
        return not overridden, overridden, overridden
    return False, True, False


def sign_off_recorded(standing: RiskSignOff | None) -> dict[str, str] | None:
    """``{at, by}`` of a version's standing sign-off, ``by`` its declared label, or ``None``
    (ADR 0103 rule 7)."""
    return None if standing is None else {"at": standing.created_at.isoformat(), "by": standing.label}


def validator_recorded(standing: ValidatorDecision | None) -> dict[str, str] | None:
    """``{at, by}`` of a version's standing Validator decision, ``by`` its declared label, or of the
    owner's latest override of it, which has no label; ``None`` when nothing is on record (ADR 0103
    rule 7)."""
    from .deployments import OVERRIDE_BY

    if standing is None:
        return None
    override = max(standing.overrides.all(), key=lambda o: o.created_at, default=None)
    if override is not None:
        return {"at": override.created_at.isoformat(), "by": OVERRIDE_BY}
    return {"at": standing.created_at.isoformat(), "by": standing.label}


def admission_evidence(tenant, ir_id: str, content_hash: str) -> dict[str, Any]:
    """A run's evidence status at admission: ``evidence`` with the standing sign-off, or
    ``exploratory`` (ADR 0036 rule 3). Pass the result to the run's create call."""
    sign_off = standing_sign_off(tenant, ir_id, content_hash) if content_hash else None
    return {"evidence_status": "evidence" if sign_off else "exploratory", "sign_off": sign_off}


def run_evidence(run: WorkspaceBacktestReference) -> dict[str, Any]:
    """A run's evidence status as backtest reads serve it (ADR 0036 rule 5)."""
    return {"status": run.evidence_status or "exploratory",
            "sign_off_id": str(run.sign_off_id) if run.sign_off_id else None}


def record_sign_off(tenant, user, *, ir_id, content_hash, limits, rationale, label) -> dict[str, Any]:
    """Record Risk's sign-off on a version (ADR 0036 rule 1). Refused for a version with any
    diagnostic, or with no limits."""
    strategy, document = _version_document(tenant, user, ir_id, content_hash)
    if strategy is None:
        return document
    if strategy_store.document_diagnostics(document):
        return _refused("version_has_diagnostics",
                        "This version has diagnostics, so it can't be signed off (ADR 0027 rule 3).")
    if not isinstance(limits, dict) or not limits or not all(
            isinstance(k, str) and k and isinstance(v, (int, float)) and not isinstance(v, bool)
            for k, v in limits.items()):
        return _refused("invalid_input", "limits must name at least one limit, each a number, such as "
                                         "{\"max_drawdown_pct\": 20}.")
    if len(json.dumps(limits)) > LIMITS_BYTES:
        return _refused("invalid_input", "limits must be 16 KB or smaller.")
    rationale, refused = _text(rationale, "rationale")
    if refused:
        return refused
    label, refused = _text(label, "label", LABEL_LIMIT)
    if refused:
        return refused
    row = RiskSignOff.objects.create(tenant=tenant, user=user, ir_id=strategy.ir_id,
                                     content_hash=str(content_hash).strip(), label=label, limits=limits,
                                     rationale=rationale)
    return {"ok": True, "sign_off": _sign_off_fields(row)}


def withdraw_sign_off(tenant, user, *, sign_off_id, reason, label) -> dict[str, Any]:
    """Withdraw a sign-off: a new record that names it, with a reason (ADR 0036 rule 2). Runs
    admitted under it keep their status. A withdrawn sign-off blocks real money only: it neither
    blocks a paper start nor warns on a running paper deployment (0149 rule 1)."""
    reason, refused = _text(reason, "reason")
    if refused:
        return refused
    label, refused = _text(label, "label", LABEL_LIMIT)
    if refused:
        return refused
    with transaction.atomic():
        target = (RiskSignOff.objects.select_for_update()
                  .filter(tenant=tenant, id=_uuid(sign_off_id), withdraws__isnull=True).first())
        if target is None:
            return _refused("not_found", "No Risk sign-off with that signOffId in this workspace.")
        from .deployments import _accessible_strategy

        if _accessible_strategy(tenant, user, target.ir_id) is None:  # as record_sign_off checks (#917)
            return _refused("not_found", "No Risk sign-off with that signOffId in this workspace.")
        if RiskSignOff.objects.filter(withdraws=target).exists():
            return _refused("already_withdrawn", "This sign-off was already withdrawn.")
        RiskSignOff.objects.create(tenant=tenant, user=user, ir_id=target.ir_id, content_hash=target.content_hash,
                                   label=label, rationale=reason, withdraws=target)
    target.refresh_from_db()
    return {"ok": True, "sign_off": _sign_off_fields(target)}


def record_validator_decision(tenant, user, *, ir_id, content_hash, decision, run_ids, reasons, label,
                              rationale="") -> dict[str, Any]:
    """Record the Validator's decision on a version (ADR 0037 rule 1). The latest one stands."""
    decision = str(decision or "").strip().lower()
    if decision not in ValidatorDecision.DECISIONS:
        return _refused("invalid_input", "decision must be accept or reject.")
    reasons = [str(r).strip() for r in (reasons or []) if str(r).strip()]
    if decision == "reject" and not reasons:
        return _refused("invalid_input", "A rejection lists one or more reasons (ADR 0037 rule 1).")
    if any(len(r) > TEXT_LIMIT for r in reasons) or len(reasons) > 50:
        return _refused("invalid_input", "At most 50 reasons, each up to 5000 characters.")
    label, refused = _text(label, "label", LABEL_LIMIT)
    if refused:
        return refused
    rationale = str(rationale or "").strip()
    if len(rationale) > TEXT_LIMIT:
        return _refused("invalid_input", "rationale must be 5000 characters or fewer.")
    strategy, document = _version_document(tenant, user, ir_id, content_hash)
    if strategy is None:
        return document
    content_hash = str(content_hash).strip()
    run_ids = list(dict.fromkeys(str(r).strip() for r in (run_ids or []) if str(r).strip()))
    if not run_ids:
        return _refused(
            "invalid_input",
            "A Validator review must name at least one run of this version that the reviewer reproduced or examined. "
            "List the run IDs in runIds.",
        )
    found = set(WorkspaceBacktestReference.objects.filter(
        tenant=tenant, ir_id=strategy.ir_id, strategy_content_hash=content_hash, run_id__in=run_ids,
    ).values_list("run_id", flat=True))
    missing = [r for r in run_ids if r not in found]
    if missing:
        return _refused("run_not_found",
                        f"These runs aren't runs of this version in this workspace: {', '.join(missing)}.")
    row = ValidatorDecision.objects.create(
        tenant=tenant, user=user, ir_id=strategy.ir_id, content_hash=content_hash, run_ids=run_ids,
        decision=decision, reasons=reasons, rationale=rationale, label=label)
    return {"ok": True, "decision": _decision_fields(row)}


def override_rejection(tenant, user, *, rejection_id, reason) -> dict[str, Any]:
    """The owner overrides one Validator rejection, with a reason (ADR 0037 rule 4). A Studio
    action: its mutation is no Apollo operation, so the MCP can't call it."""
    if not TenantMembership.objects.filter(tenant=tenant, user=user, role=TenantUserRole.OWNER,
                                           is_accepted=True).exists():
        return _refused("owner_only", "Only the workspace's owner can override a Validator review's rejection.")
    reason, refused = _text(reason, "reason")
    if refused:
        return refused
    rejection = ValidatorDecision.objects.filter(tenant=tenant, id=_uuid(rejection_id)).first()
    if rejection is None:
        return _refused("not_found", "That rejection wasn't found in this workspace. Reload the page and try again.")
    if rejection.decision != "reject":
        return _refused("not_a_rejection", "Only a rejection can be overridden.")
    row = ValidatorOverride.objects.create(tenant=tenant, user=user, rejection=rejection, reason=reason)
    return {"ok": True, "override": _override_fields(row)}


def version_records(tenant, user, *, ir_id, content_hash=None) -> dict[str, Any]:
    """A strategy's sign-offs, Validator decisions and overrides, newest first, with what stands
    on each version (ADR 0036 rule 5, 0037 rule 5). ``content_hash`` narrows it to one version.

    ``reviews`` is the Risk and Validator entries of ``content_hash``, or of the current saved version
    without one (ADR 0103 rule 7). It is empty for a hash that isn't a saved version of the strategy."""
    from . import promotion_records
    from .deployments import _accessible_strategy

    content_hash = str(content_hash or "").strip()
    strategy = _accessible_strategy(tenant, user, str(ir_id or "").strip())
    if strategy is None:
        return _refused("not_found", "No version 3 strategy with that irId that you may use in this workspace.")
    sign_offs = RiskSignOff.objects.filter(tenant=tenant, ir_id=strategy.ir_id, withdraws__isnull=True)
    decisions = ValidatorDecision.objects.filter(tenant=tenant, ir_id=strategy.ir_id).select_related(
        "user__profile").prefetch_related("overrides__user__profile")
    if content_hash:
        sign_offs = sign_offs.filter(content_hash=content_hash)
        decisions = decisions.filter(content_hash=content_hash)
    by_hash: dict[str, list[ValidatorDecision]] = {}
    for row in decisions.order_by("-created_at"):
        by_hash.setdefault(row.content_hash, []).append(row)
    versions = {h: _standing(rows) for h, rows in by_hash.items()}
    hashes = sorted({*sign_offs.values_list("content_hash", flat=True), *versions})
    saved = strategy_store.first_saved((strategy, h) for h in [*hashes, strategy.content_hash])  # ADR 0026 rule 7
    reviewed = content_hash or strategy.content_hash
    is_saved = reviewed == strategy.content_hash or reviewed in hashes or StrategyRevision.objects.filter(
        strategy=strategy, content_hash=reviewed).exists()
    return {
        "ok": True,
        "ir_id": strategy.ir_id,
        "current_content_hash": strategy.content_hash,
        "current_saved_at": saved.get((strategy.pk, strategy.content_hash)),
        "versions": [
            {
                "content_hash": h,
                "saved_at": saved.get((strategy.pk, h)),
                "standing_sign_off_id": (lambda s: str(s.id) if s else None)(
                    standing_sign_off(tenant, strategy.ir_id, h)),
                "standing_decision": versions[h].decision if h in versions else None,
                "standing_decision_id": str(versions[h].id) if h in versions else None,
                "rejection_overridden": bool(h in versions and versions[h].decision == "reject"
                                             and versions[h].overrides.all()),
            }
            for h in hashes
        ],
        "reviews": promotion_records.reviews(tenant, strategy.ir_id, reviewed) if is_saved else [],
        "sign_offs": [_sign_off_fields(row) for row in sign_offs.select_related(
            "user__profile", "withdrawal__user__profile")],
        "decisions": [_decision_fields(row) for row in decisions],
    }


def _uuid(value) -> str | None:
    import uuid

    try:
        return str(uuid.UUID(str(value or "").strip()))
    except ValueError:
        return None


__all__ = ["admission_evidence", "override_rejection", "record_sign_off", "record_validator_decision",
           "run_evidence", "sign_off_recorded", "standing_decision", "standing_sign_off", "validator_recorded",
           "validator_verdict", "version_records", "withdraw_sign_off"]
