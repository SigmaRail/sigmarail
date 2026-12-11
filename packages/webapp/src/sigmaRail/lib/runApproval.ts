/**
 * One run's approval for paper, read the same way on its run page and on Deploy (#949 point 1):
 * the run's evidence and its version's records give every missing step, where the gate names only
 * its first refusal (#904).
 */
import { useQuery } from "@tanstack/react-query";
import { fetchBacktestJob } from "../api/backtests";
import { fetchStrategyEvidence } from "../api/evidence";
import { NOT_APPROVED_WORDS } from "../api/paperDeployments";
import { approvalLines, type ApprovalLine } from "./approvalChecklist";

/** Whether the checklist applies: the gate passed (null) or refused for an approval reason. */
export function approvalApplies(code: string | null | undefined): boolean {
  return code === null || (code !== undefined && code !== "not_promoted" && Boolean(NOT_APPROVED_WORDS[code]));
}

/** The run's approval lines, or null while unread or when they don't apply. */
export function useRunApproval(runId: string | null | undefined, irId: string, code: string | null | undefined) {
  const enabled = Boolean(runId && irId) && approvalApplies(code);
  const jobQuery = useQuery({
    queryKey: ["backtest-job", runId],
    queryFn: () => fetchBacktestJob(runId!),
    enabled,
    staleTime: 60_000,
  });
  const contentHash = String(jobQuery.data?.strategy_content_hash ?? "");
  const evidenceQuery = useQuery({
    queryKey: ["strategy-evidence", irId, contentHash],
    queryFn: () => fetchStrategyEvidence(irId, contentHash),
    enabled: enabled && Boolean(contentHash),
    staleTime: 60_000,
  });
  const lines =
    enabled && jobQuery.data && evidenceQuery.data
      ? approvalLines({ evidence: jobQuery.data.evidence, records: evidenceQuery.data, contentHash, gateCode: code ?? null })
      : null;
  return { lines, jobQuery, evidenceQuery, contentHash };
}

/**
 * Every missing step, said once as what happens next: "Risk signs off this version's limits and
 * the Validator accepts it; then run it again." Null when nothing is missing or the lines are unread.
 */
export function nextFromLines(lines: ApprovalLine[] | null): string | null {
  if (!lines) return null;
  const unmet = lines.filter((line) => line.met === false);
  const has = (code: ApprovalLine["code"]) => unmet.some((line) => line.code === code && !line.signedOffSince);
  const steps: string[] = [];
  if (has("risk_sign_off_withdrawn")) steps.push("Risk signs off this version's limits again");
  if (has("risk_sign_off_missing")) steps.push("Risk signs off this version's limits");
  if (has("validator_rejected")) steps.push("the owner overrides the Validator's rejection");
  if (has("validator_accept_missing")) steps.push("the Validator accepts this version");
  if (has("costs_not_stated")) steps.push("the run's trading costs are stated");
  // A new run is needed whenever the run itself can't count: Risk's line or its costs (ADR 0036 rule 3).
  const needsRun: ApprovalLine["code"][] = ["risk_sign_off_withdrawn", "risk_sign_off_missing", "costs_not_stated"];
  const rerun = unmet.some((line) => needsRun.includes(line.code));
  if (steps.length === 0) return rerun ? "Run a new backtest of this version." : null;
  const joined = steps.length > 1 ? `${steps.slice(0, -1).join(", ")} and ${steps[steps.length - 1]}` : steps[0]!;
  const sentence = `${joined[0]!.toUpperCase()}${joined.slice(1)}`;
  return rerun ? `${sentence}; then run it again.` : `${sentence}.`;
}
