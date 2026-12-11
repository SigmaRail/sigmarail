"""What the version 3 promotion gate reads about an approval run's sign-offs (#883, #904).

ADR 0037 rule 3, with ADR 0036 and ADR 0065 rule 8. A paper start needs, on the approval run:

1. its evidence status is ``evidence`` with a Risk ``sign_off_id``, not ``exploratory`` (0036 rule 3);
2. that sign-off has no later withdrawal (0036 rule 2);
3. no Validator rejection stands on its ``strategy_content_hash``: a rejection stands until an
   owner override names it, and a later ``accept`` doesn't clear it (0037 rules 2 and 4, #936);
4. the Validator accepted that version of its ``ir_id``, or the owner overrode its rejection
   (owner, 2026-12-11);
5. its stated costs are on record (0065 rule 8): the costs the run was admitted with, which every
   run must state (ADR 0007), still read as run costs.

Each failed check is one refusal code (0037 rule 5). :func:`load` reads the stores ``evidence``
writes. The gate fails closed: nothing here may pass a run whose record can't be read.
"""

from __future__ import annotations

from dataclasses import dataclass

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


def load(run: WorkspaceBacktestReference) -> PromotionRecord | None:
    """The run's promotion record, read from the 0036 and 0037 stores (#904)."""
    from . import evidence

    rejection_stands, validator_accepted = evidence.validator_verdict(
        run.tenant, run.ir_id, run.strategy_content_hash)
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


def refusal(record: PromotionRecord | None) -> tuple[str, str] | None:
    """The first failed check's ``(code, detail)``, or ``None`` when the run may be promoted."""
    if record is None:
        return ("not_promoted", "the approval run's sign-off records could not be read")
    if record.evidence_status != "evidence" or not record.sign_off_id:
        return ("risk_sign_off_missing",
                f"the approval run's evidence status is {record.evidence_status or 'not recorded'}, "
                "not evidence with a Risk sign-off (ADR 0036 rule 3)")
    if record.sign_off_withdrawn:
        return ("risk_sign_off_withdrawn",
                f"Risk sign-off {record.sign_off_id} was withdrawn (ADR 0036 rule 2)")
    if record.rejection_stands:
        return ("validator_rejected",
                "a Validator rejection stands on this strategy content hash (ADR 0037 rule 2)")
    if not record.validator_accepted:
        return ("validator_accept_missing",
                "the Validator hasn't accepted this strategy content hash (owner decision, 2026-12-11)")
    if not record.costs_stated:
        return ("costs_not_stated", "the approval run's stated costs are not on record (ADR 0065 rule 8)")
    return None
