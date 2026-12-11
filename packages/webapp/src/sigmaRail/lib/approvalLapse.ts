/**
 * Whether a running paper deployment's approval was withdrawn after it started (#942 point 2).
 * A Risk withdrawal or a Validator rejection doesn't stop a running deployment (ADR 0100 rule 6);
 * Studio says so, from the same records the promotion gate reads (ADR 0036, 0037).
 */
import { useQueries } from "@tanstack/react-query";
import { fetchStrategyEvidence, type StrategyEvidence } from "../api/evidence";
import { holdsSlot, type PaperDeployment } from "../api/paperDeployments";

export const keepsRunning = (why: string) => `Its approval was withdrawn (${why}); it keeps running until you stop it.`;

function after(when: string | null | undefined, start: number): boolean {
  const at = when ? Date.parse(when) : NaN;
  return Number.isFinite(at) && at > start;
}

/** Why the deployment's approval lapsed since its start, or null. Only a record made after the start counts. */
export function approvalLapse(deployment: PaperDeployment, evidence: StrategyEvidence | undefined): string | null {
  const hash = deployment.strategy_content_hash;
  if (!evidence || !hash || !holdsSlot(deployment)) return null;
  const start = Date.parse(deployment.requested_at ?? deployment.created_at ?? "");
  if (!Number.isFinite(start)) return null;
  const version = evidence.versions.find((v) => v.content_hash === hash);
  if (version?.standing_decision === "reject" && !version.rejection_overridden) {
    const rejection = evidence.decisions.find((d) => d.decision_id === version.standing_decision_id);
    if (after(rejection?.recorded_at, start)) return "the Validator rejected this version";
  }
  if (!version?.standing_sign_off_id) {
    const withdrawn = evidence.sign_offs.some((s) => s.content_hash === hash && after(s.withdrawal?.recorded_at, start));
    if (withdrawn) return "Risk withdrew its sign-off";
  }
  return null;
}

/** The lapse of each running deployment, keyed by deployment id; read under Deploy's evidence key. */
export function useApprovalLapses(deployments: PaperDeployment[]): Record<string, string> {
  const running = deployments.filter((d) => holdsSlot(d) && d.ir_id && d.strategy_content_hash);
  const queries = useQueries({
    queries: running.map((d) => ({
      queryKey: ["strategy-evidence", d.ir_id!, d.strategy_content_hash!],
      queryFn: () => fetchStrategyEvidence(d.ir_id!, d.strategy_content_hash!),
      staleTime: 60_000,
    })),
  });
  const lapses: Record<string, string> = {};
  running.forEach((d, i) => {
    const why = approvalLapse(d, queries[i]?.data);
    if (why) lapses[d.deployment_id] = why;
  });
  return lapses;
}
