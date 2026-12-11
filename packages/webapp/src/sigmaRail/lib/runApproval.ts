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
  const missing = (id: ApprovalLine["id"]) => lines.find((line) => line.id === id && line.met === false);
  const risk = missing("risk");
  const validator = missing("validator");
  const costs = missing("costs");
  const steps: string[] = [];
  if (risk) {
    steps.push(
      /withdrew/.test(risk.text)
        ? "Risk signs off this version's limits again"
        : /started before Risk signed off/.test(risk.text)
          ? ""
          : "Risk signs off this version's limits",
    );
  }
  if (validator) {
    steps.push(/rejected/.test(validator.text) ? "the owner overrides the Validator's rejection" : "the Validator accepts this version");
  }
  if (costs) steps.push("the run's trading costs are stated");
  const said = steps.filter(Boolean);
  const rerun = Boolean(risk) || Boolean(costs);
  if (said.length === 0) return rerun ? "Run a new backtest of this version." : null;
  const joined = said.length > 1 ? `${said.slice(0, -1).join(", ")} and ${said[said.length - 1]}` : said[0]!;
  const sentence = `${joined[0]!.toUpperCase()}${joined.slice(1)}`;
  return rerun ? `${sentence}; then run it again.` : `${sentence}.`;
}
