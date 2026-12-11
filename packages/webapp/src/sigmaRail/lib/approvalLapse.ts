/**
 * Whether a running paper deployment's version stopped passing the paper gate's version checks
 * after it started (#942 point 2). A Risk withdrawal or a Validator rejection doesn't stop a running
 * deployment (ADR 0100 rule 6); Studio names what changed, says it keeps running, and that a new
 * start will be refused (the Architect's decision on #942).
 */
import { useQueries } from "@tanstack/react-query";
import { fetchStrategyEvidence, type StrategyEvidence } from "../api/evidence";
import { holdsSlot, type PaperDeployment } from "../api/paperDeployments";

/** The gate's version codes that can change after a start (ADR 0036 rule 2, 0037 rule 2). */
export type LapseCode = "risk_sign_off_withdrawn" | "validator_rejected" | "validator_accept_missing";

const WHAT_CHANGED: Record<LapseCode, string> = {
  risk_sign_off_withdrawn: "Since this deployment started, Risk withdrew its sign-off on this version.",
  validator_rejected: "Since this deployment started, the Validator rejected this version.",
  validator_accept_missing: "This version doesn't have the Validator's accept, which paper now needs.",
};

/** The stage bar's Paper chip, in a few words. */
export const LAPSE_CHIP: Record<LapseCode, string> = {
  risk_sign_off_withdrawn: "sign-off withdrawn",
  validator_rejected: "Validator rejected",
  validator_accept_missing: "no Validator accept",
};

export function lapseWords(code: LapseCode): string {
  return `${WHAT_CHANGED[code]} It keeps running until you stop it. A new start will be refused until this is resolved.`;
}

function after(when: string | null | undefined, start: number): boolean {
  const at = when ? Date.parse(when) : NaN;
  return Number.isFinite(at) && at > start;
}

/** What changed on the deployment's version since its start, or null. Only a record made after the start counts. */
export function approvalLapse(deployment: PaperDeployment, evidence: StrategyEvidence | undefined): LapseCode | null {
  const hash = deployment.strategy_content_hash;
  if (!evidence || !hash || !holdsSlot(deployment)) return null;
  const start = Date.parse(deployment.requested_at ?? deployment.created_at ?? "");
  if (!Number.isFinite(start)) return null;
  const version = evidence.versions.find((v) => v.content_hash === hash);
  if (version?.standing_decision === "reject" && !version.rejection_overridden) {
    const rejection = evidence.decisions.find((d) => d.decision_id === version.standing_decision_id);
    if (after(rejection?.recorded_at, start)) return "validator_rejected";
  }
  if (!version?.standing_sign_off_id) {
    const withdrawn = evidence.sign_offs.some((s) => s.content_hash === hash && after(s.withdrawal?.recorded_at, start));
    if (withdrawn) return "risk_sign_off_withdrawn";
  }
  return null;
}

/** The lapse of each running deployment, keyed by deployment id; read under Deploy's evidence key. */
export function useApprovalLapses(deployments: PaperDeployment[]): Record<string, LapseCode> {
  const running = deployments.filter((d) => holdsSlot(d) && d.ir_id && d.strategy_content_hash);
  const queries = useQueries({
    queries: running.map((d) => ({
      queryKey: ["strategy-evidence", d.ir_id!, d.strategy_content_hash!],
      queryFn: () => fetchStrategyEvidence(d.ir_id!, d.strategy_content_hash!),
      staleTime: 60_000,
    })),
  });
  const lapses: Record<string, LapseCode> = {};
  running.forEach((d, i) => {
    const code = approvalLapse(d, queries[i]?.data);
    if (code) lapses[d.deployment_id] = code;
  });
  return lapses;
}
