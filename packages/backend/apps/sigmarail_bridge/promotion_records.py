"""What the version 3 promotion gate reads about an approval run's sign-offs (#883, #904).

ADR 0037 rule 3, with ADR 0036, ADR 0065 rule 8 and ADR 0149. A live start needs all of these on
the approval run; a paper start needs 3 to 5, so its run may be ``exploratory`` (0149 rule 1):

1. its evidence status is ``evidence`` with a Risk ``sign_off_id``, not ``exploratory`` (0036 rule 3);
2. that sign-off has no later withdrawal (0036 rule 2);
3. no Validator rejection stands on its ``strategy_content_hash``: a rejection stands until an
   owner override names it, and a later ``accept`` doesn't clear it (0037 rules 2 and 4, #936);
4. the Validator accepted that version of its ``ir_id``, or the owner overrode its rejection
   (owner, 2026-12-11);
5. its stated costs are on record (0065 rule 8): the costs the run was admitted with, which every
   run must state (ADR 0007), still read as run costs.

Each failed check is one refusal code (0037 rule 5). :func:`checks` answers every approval area the
start's mode needs (:data:`AREAS`), each with its sentence and next step (ADR 0103 rule 3), who takes
that step and what is on record (rule 7); :func:`refusal` is its first failure. :func:`reviews`
answers the Risk and Validator areas of a version with no run chosen (rule 7).
:func:`load` reads the stores ``evidence`` writes. The gate
fails closed: nothing here may pass a run whose record can't be read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import RiskSignOff, WorkspaceBacktestReference


@dataclass(frozen=True)
class PromotionRecord:
    """An approval run's sign-offs, as the 0036 and 0037 stores hold them."""

    evidence_status: str | None  # "evidence" or "exploratory"
    sign_off_id: str | None
    sign_off_withdrawn: bool
    #: A Validator rejection on the run's version that no owner override names (0037 rules 2, 4).
    rejection_stands: bool
    #: The Validator accepted the run's version, or the owner overrode its rejection.
    validator_accepted: bool
    costs_stated: bool
    #: The run's version has a standing Risk sign-off, whether or not the run was made under it. A run
    #: made before it still fails ``risk_sign_off_missing``; only its words differ (ADR 0103 rule 4).
    version_signed_off: bool = False
    #: The version is accepted through the owner's override of the Validator's rejection, not an accept.
    validator_overrode: bool = False
    #: The version's standing sign-off, and its standing Validator decision or the owner's override of
    #: it, as ``{at, by}``; ``None`` when nothing stands (ADR 0103 rule 7).
    sign_off_recorded: dict[str, str] | None = None
    validator_recorded: dict[str, str] | None = None


#: The two kinds of start. Every caller names one, so the shorter paper list is never a default.
PAPER, LIVE = "paper", "live"

#: Each mode's approval areas, in the order the gate serves them (ADR 0103 rule 3). Risk's sign-off
#: is for real money only (ADR 0149); no live start exists yet (ADR 0100 rule 5).
AREAS = {PAPER: ("validator", "costs"), LIVE: ("risk", "validator", "costs")}


def load(run: WorkspaceBacktestReference) -> PromotionRecord | None:
    """The run's promotion record, read from the 0036 and 0037 stores (#904)."""
    from . import evidence

    decision = evidence.standing_decision(run.tenant, run.ir_id, run.strategy_content_hash)
    rejection_stands, validator_accepted, validator_overrode = evidence.validator_verdict(decision)
    sign_off = evidence.standing_sign_off(run.tenant, run.ir_id, run.strategy_content_hash)
    # A sign-off counts only for the version it names: the run's own irId and content hash (#917).
    own = bool(run.sign_off_id) and RiskSignOff.objects.filter(
        id=run.sign_off_id, tenant=run.tenant, ir_id=run.ir_id, content_hash=run.strategy_content_hash).exists()
    return PromotionRecord(
        evidence_status=run.evidence_status,
        sign_off_id=str(run.sign_off_id) if own else None,
        sign_off_withdrawn=bool(run.sign_off_id) and RiskSignOff.objects.filter(withdraws_id=run.sign_off_id).exists(),
        rejection_stands=rejection_stands,
        validator_accepted=validator_accepted,
        costs_stated=_costs_stated(run),
        version_signed_off=sign_off is not None,
        validator_overrode=validator_overrode,
        sign_off_recorded=evidence.sign_off_recorded(sign_off),
        validator_recorded=evidence.validator_recorded(decision),
    )


def _costs_stated(run: WorkspaceBacktestReference) -> bool:
    """The run's admitted costs read as run costs (ADR 0007: every run states them, no defaults)."""
    from sigmarail_spec.run_costs import RunCostsError, parse_run_costs

    costs = (run.configuration or {}).get("cost_assumptions")
    if not costs:
        return False
    try:
        parse_run_costs(costs)
    except RunCostsError:
        return False
    return True


def _failures(record: PromotionRecord | None, mode: str) -> dict[str, tuple[str, str] | None]:
    """Each of the mode's areas' failed check as ``(code, detail)``, or ``None`` when it passes."""
    areas = AREAS[mode]
    if record is None:
        unread = ("not_promoted", "the approval run's approval records could not be read")
        return dict.fromkeys(areas, unread)
    risk = validator = costs = None
    if record.evidence_status != "evidence" or not record.sign_off_id:
        risk = ("risk_sign_off_missing",
                f"the approval run's evidence status is {record.evidence_status or 'not recorded'}, "
                "not evidence with a Risk sign-off (ADR 0036 rule 3)")
    elif record.sign_off_withdrawn:
        risk = ("risk_sign_off_withdrawn", f"Risk sign-off {record.sign_off_id} was withdrawn (ADR 0036 rule 2)")
    if record.rejection_stands:
        validator = ("validator_rejected",
                     "a Validator review's rejection stands on this strategy content hash (ADR 0037 rule 2)")
    elif not record.validator_accepted:
        validator = ("validator_accept_missing",
                     "no Validator review has accepted this strategy content hash (owner decision, 2026-12-11)")
    if not record.costs_stated:
        costs = ("costs_not_stated", "the approval run's stated costs are not on record (ADR 0065 rule 8)")
    failed = {"risk": risk, "validator": validator, "costs": costs}
    return {area: failed[area] for area in areas}


#: Who takes the step that clears a failing area (ADR 0103 rule 7). Every other code is ``you``.
ACTORS = {"risk_sign_off_missing": "risk_review", "risk_sign_off_withdrawn": "risk_review",
          "validator_accept_missing": "validator_review"}


def _entry(area: str, code: str | None, message: str, next_step: str | None, actor: str | None,
           recorded: dict[str, str] | None) -> dict[str, Any]:
    from .deployments import TITLES

    return {"area": area, "title": TITLES[area], "passed": code is None, "code": code, "message": message,
            "next": next_step, "actor": actor, "recorded": recorded}


def checks(record: PromotionRecord | None, mode: str) -> list[dict[str, Any]]:
    """Every approval area of ``mode``, in order, as ``{area, title, passed, code, message, next, actor,
    recorded}`` (ADR 0103 rules 3 and 7).

    ``code``, ``next`` and ``actor`` are null when the area passes; ``message`` is its sentence either
    way. ``recorded`` is what is on record for the version, whether or not the area passes.
    A failing line states only the fact (``MISSING_WORDS``): it sits under the gate's verdict and
    beside its next step, so it repeats neither (#963 review). A run made before its version's
    standing sign-off keeps ``risk_sign_off_missing``, and its sentence and next step say so (rule 4).
    """
    from .deployments import MISSING_WORDS, NEXT_WORDS, NOT_CHECKED, OVERRIDE_PASSED, PASSED_WORDS, RUN_BEFORE_SIGN_OFF

    on_record = {} if record is None else {"risk": record.sign_off_recorded, "validator": record.validator_recorded}
    served = []
    for area, failed in _failures(record, mode).items():
        if failed is None:
            message = PASSED_WORDS[area]
            if area == "validator" and record.validator_overrode:
                message = OVERRIDE_PASSED
            served.append(_entry(area, None, message, None, None, on_record.get(area)))
            continue
        code = failed[0]
        message, next_step, actor = MISSING_WORDS[code], NEXT_WORDS[code], ACTORS.get(code, "you")
        if record is None and served:  # the first area says why
            message = NOT_CHECKED
        if _signed_since(record, area):
            # A sign-off now stands on the version, so a new backtest of it is the next step.
            next_step, actor = RUN_BEFORE_SIGN_OFF["next"], "you"
            if code == "risk_sign_off_missing":
                message = RUN_BEFORE_SIGN_OFF["missing"]
        served.append(_entry(area, code, message, next_step, actor, on_record.get(area)))
    return served


def reviews(tenant, ir_id: str, content_hash: str) -> list[dict[str, Any]]:
    """The ``risk`` and ``validator`` entries of a version, in :func:`checks`' shape, from the version's
    records alone (ADR 0103 rule 7). Their sentences speak of the version, not of a run."""
    from . import evidence
    from .deployments import (
        MISSING_WORDS, NEXT_WORDS, OVERRIDE_PASSED, PASSED_WORDS, REVIEW_NEEDS_RUN, REVIEW_RISK_MISSING,
        REVIEW_RISK_NEXT, REVIEW_RISK_PASSED,
    )

    sign_off = evidence.standing_sign_off(tenant, ir_id, content_hash)
    if sign_off is not None:
        risk = _entry("risk", None, REVIEW_RISK_PASSED, None, None, evidence.sign_off_recorded(sign_off))
    else:
        withdrawn = RiskSignOff.objects.filter(tenant=tenant, ir_id=ir_id, content_hash=content_hash,
                                               withdraws__isnull=True).exists()
        code = "risk_sign_off_withdrawn" if withdrawn else "risk_sign_off_missing"
        risk = _entry("risk", code, REVIEW_RISK_MISSING[code], REVIEW_RISK_NEXT, ACTORS[code], None)

    decision = evidence.standing_decision(tenant, ir_id, content_hash)
    recorded = evidence.validator_recorded(decision)
    rejection_stands, accepted, overrode = evidence.validator_verdict(decision)
    if accepted:
        message = OVERRIDE_PASSED if overrode else PASSED_WORDS["validator"]
        validator = _entry("validator", None, message, None, None, recorded)
    else:
        code = "validator_rejected" if rejection_stands else "validator_accept_missing"
        next_step = NEXT_WORDS[code] if rejection_stands else f"{REVIEW_NEEDS_RUN} {NEXT_WORDS[code]}"
        validator = _entry("validator", code, MISSING_WORDS[code], next_step, ACTORS.get(code, "you"), recorded)
    return [risk, validator]


def _signed_since(record: PromotionRecord | None, area: str) -> bool:
    """The risk area fails, but a sign-off now stands on the version (ADR 0103 rule 4)."""
    return area == "risk" and record is not None and record.version_signed_off


def refusal_sentence(record: PromotionRecord | None, mode: str) -> str | None:
    """The standalone sentence for :func:`refusal`'s code, which names a run made before its
    version's sign-off (ADR 0103 rule 4), or ``None`` when the run may be promoted."""
    from .deployments import RUN_BEFORE_SIGN_OFF, refusal_message

    refused = refusal(record, mode)
    if refused is None:
        return None
    if refused[0] == "risk_sign_off_missing" and _signed_since(record, "risk"):
        return RUN_BEFORE_SIGN_OFF["refusal"]
    return refusal_message(refused[0])


def refusal(record: PromotionRecord | None, mode: str) -> tuple[str, str] | None:
    """The first failed check's ``(code, detail)``, in :data:`AREAS` order, or ``None`` when the run
    may be promoted."""
    return next((failed for failed in _failures(record, mode).values() if failed is not None), None)
