import { useQueries } from "@tanstack/react-query";

import { fetchPromotionGate } from "../api/live";
import type { BacktestRunSummary, PromotionGateResult } from "../types";
import { gateCode } from "./deployVerdict";

/** How many of the latest finished runs are asked about; the gate is per run. */
export const READINESS_SAMPLE = 5;

/**
 * Whether any run can go to paper now, said before anyone chooses a run (#923). Asked of the
 * gate for the latest finished runs that trade at the open: "closed" when every one is refused.
 * The words come from the gate's own refusal, so when runs get approved (#904) the screens go
 * back to inviting a deployment with no change here.
 */
export type PaperReadiness =
  | { kind: "checking" }
  | { kind: "open" }
  | { kind: "closed"; text: string }
  | { kind: "unknown"; text: string };

/** Said where there's no run list to choose from, as on Monitor (#949 point 2). */
export const NONE_APPROVED_LEAD = "None of the latest finished runs is approved for paper yet.";

export const NONE_APPROVED = `${NONE_APPROVED_LEAD} Choose a run to see what it still needs.`;

export const READINESS_CHECKING = "Checking whether any run can go to paper…";

export const COULD_NOT_CHECK = "Studio couldn't check whether any run can go to paper just now. Try again in a minute.";

/** One run's gate answer: passed, refused (with its code), or the check itself failed (#923 review). */
export type GateAnswer = { kind: "ok" } | { kind: "refused"; code: string } | { kind: "failed" } | undefined;

export function gateAnswer(gate: PromotionGateResult | undefined, error: unknown, loading: boolean): GateAnswer {
  if (loading) return undefined;
  if (gate?.ok) return { kind: "ok" };
  // An answer with a code is the gate refusing; one without (no login, no access, the server down)
  // says nothing about approval, and not_promoted means the sign-off records couldn't be read (#904).
  const code = gateCode(gate, error);
  if (!code || code === "not_promoted") return { kind: "failed" };
  return { kind: "refused", code };
}

export function readinessFrom(answers: GateAnswer[]): PaperReadiness {
  if (answers.length === 0) return { kind: "open" };
  if (answers.some((answer) => answer === undefined)) return { kind: "checking" };
  if (answers.some((answer) => answer!.kind === "ok")) return { kind: "open" };
  if (answers.some((answer) => answer!.kind === "failed")) return { kind: "unknown", text: COULD_NOT_CHECK };
  return { kind: "closed", text: NONE_APPROVED };
}

export function usePaperReadiness(runs: BacktestRunSummary[] | undefined): PaperReadiness {
  const sample = (runs ?? [])
    .filter((run) => run.status === "done" && run.ir_id && run.schedule?.decide !== "at_close")
    .slice(0, READINESS_SAMPLE);
  const gates = useQueries({
    queries: sample.map((run) => ({
      queryKey: ["promotion-gate", run.run_id, run.ir_id!.trim()],
      queryFn: () => fetchPromotionGate(run.ir_id!.trim(), run.run_id),
      retry: false,
      staleTime: 60_000,
    })),
  });
  if (!runs) return { kind: "checking" };
  return readinessFrom(gates.map((gate) => gateAnswer(gate.data, gate.error, gate.isLoading)));
}
