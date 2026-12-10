"""What the version 3 promotion gate reads about an approval run's sign-offs (#883).

ADR 0037 rule 3, with ADR 0036 and ADR 0065 rule 8. A paper start needs, on the approval run:

1. its evidence status is ``evidence`` with a Risk ``sign_off_id``, not ``exploratory`` (0036 rule 3);
2. that sign-off has no later withdrawal (0036 rule 2);
3. no Validator rejection stands on its ``strategy_content_hash``, unless an owner override names
   it; the latest decision on the hash stands (0037 rules 2 and 4). An ``accept`` is not required;
4. its stated costs are on record (0065 rule 8).

Each failed check is one refusal code (0037 rule 5). The stores these come from (0036's sign-off
table and the evidence field on the run, 0037's decision and override tables, the stated costs)
are not built yet: #904 builds them and fills in :func:`load`. Until then :func:`load` returns
``None`` and the gate refuses every start as ``not_promoted``. The gate fails closed: nothing
here may pass a run whose record can't be read.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import WorkspaceBacktestReference


@dataclass(frozen=True)
class PromotionRecord:
    """An approval run's sign-offs, as the 0036 and 0037 stores hold them."""

    evidence_status: str | None  # "evidence" or "exploratory"
    sign_off_id: str | None
    sign_off_withdrawn: bool
    #: The latest Validator decision on the run's strategy_content_hash: "accept", "reject" or None.
    standing_decision: str | None
    #: An owner override names the standing rejection (0037 rule 4).
    rejection_overridden: bool
    costs_stated: bool


def load(run: WorkspaceBacktestReference) -> PromotionRecord | None:
    """The run's promotion record; ``None`` while the stores don't exist (#904)."""
    return None


def refusal(record: PromotionRecord | None) -> tuple[str, str] | None:
    """The first failed check's ``(code, detail)``, or ``None`` when the run may be promoted."""
    if record is None:
        return ("not_promoted",
                "the Risk sign-off and Validator decision records (ADR 0036, 0037) are not stored yet "
                "(#904), so no run can be promoted to paper")
    if record.evidence_status != "evidence" or not record.sign_off_id:
        return ("risk_sign_off_missing",
                f"the approval run's evidence status is {record.evidence_status or 'not recorded'}, "
                "not evidence with a Risk sign-off (ADR 0036 rule 3)")
    if record.sign_off_withdrawn:
        return ("risk_sign_off_withdrawn",
                f"Risk sign-off {record.sign_off_id} was withdrawn (ADR 0036 rule 2)")
    if record.standing_decision == "reject" and not record.rejection_overridden:
        return ("validator_rejected",
                "a Validator rejection stands on this strategy content hash (ADR 0037 rule 2)")
    if not record.costs_stated:
        return ("costs_not_stated", "the approval run's stated costs are not on record (ADR 0065 rule 8)")
    return None
