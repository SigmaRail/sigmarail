import type { StrategyEvidence } from "../api/evidence";
import type { RunEvidence } from "../types";

/**
 * What a run still needs before it can approve a paper deployment, each part on its own line
 * (#904): the gate says only the first refusal. The rules are ADR 0036 rule 3 (a run is evidence
 * only if a Risk sign-off stood on its version when it started, fixed for good) and ADR 0037
 * rule 3 (no standing Validator rejection unless the owner overrode it; costs stated), and since
 * #936 the Validator's standing accept is required. A rejection stands over a later accept on the
 * same version until the owner overrides it; the backend serves it as the standing decision.
 */
/** Why a line is unmet, for what comes next (#957): read the code, never the text. */
export type ApprovalReason =
  | "risk_withdrawn"
  | "run_before_sign_off"
  | "risk_missing"
  | "validator_rejected"
  | "validator_missing"
  | "costs_missing";

export type ApprovalLine = { id: "risk" | "validator" | "costs"; met: boolean | null; text: string; reason?: ApprovalReason };

export function approvalLines({
  evidence,
  records,
  contentHash,
  gateCode,
}: {
  evidence: RunEvidence | null | undefined;
  records: StrategyEvidence | undefined;
  contentHash: string;
  /** The gate's refusal code; null when it passed. */
  gateCode: string | null;
}): ApprovalLine[] {
  const version = records?.versions.find((v) => v.content_hash === contentHash);
  const lines: ApprovalLine[] = [];

  if (evidence?.status === "evidence") {
    const signOff = records?.sign_offs.find((s) => s.sign_off_id === evidence.sign_off_id);
    lines.push(
      signOff?.withdrawn
        ? { id: "risk", met: false, reason: "risk_withdrawn", text: "Risk withdrew the sign-off this run was made under." }
        : { id: "risk", met: true, text: "Risk had signed off this version's limits when this run started." },
    );
  } else if (version?.standing_sign_off_id) {
    lines.push({
      id: "risk",
      met: false,
      reason: "run_before_sign_off",
      text: "This run started before Risk signed off this version, so it can't approve a deployment. A new backtest of this version can.",
    });
  } else {
    lines.push({
      id: "risk",
      met: false,
      reason: "risk_missing",
      text: "Risk hasn't signed off this version's limits. A backtest started after Risk signs off can approve a deployment.",
    });
  }

  if (version?.standing_decision === "reject") {
    const decision = records?.decisions.find((d) => d.decision_id === version.standing_decision_id);
    const reasons = (decision?.reasons ?? []).filter(Boolean);
    lines.push(
      version.rejection_overridden
        ? { id: "validator", met: true, text: "The Validator rejected this version, and the owner overrode the rejection." }
        : {
            id: "validator",
            met: false,
            reason: "validator_rejected",
            text: reasons.length ? `The Validator rejected this version: ${reasons.join("; ")}` : "The Validator rejected this version.",
          },
    );
  } else if (version?.standing_decision === "accept") {
    lines.push({ id: "validator", met: true, text: "The Validator accepted this version." });
  } else {
    lines.push({ id: "validator", met: false, reason: "validator_missing", text: "The Validator hasn't accepted this version yet. Paper needs its accept." });
  }

  if (gateCode === "costs_not_stated") {
    lines.push({ id: "costs", met: false, reason: "costs_missing", text: "This run's trading costs haven't been stated." });
  } else if (gateCode === null) {
    lines.push({ id: "costs", met: true, text: "This run's trading costs are stated." });
  }
  return lines;
}
