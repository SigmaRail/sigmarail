import { useQueries } from "@tanstack/react-query";

import { fetchPromotionGate } from "../api/live";
import { NOT_APPROVED_WORDS } from "../api/paperDeployments";
import type { BacktestRunSummary } from "../types";
import { GATE_REASONS, gateCode } from "./deployVerdict";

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
  | { kind: "closed"; text: string };

export const NONE_APPROVED =
  "None of the latest finished runs is approved for paper yet. Choose a run to see what it still needs.";

export function readinessFrom(codes: Array<string | null | undefined>): PaperReadiness {
  if (codes.length === 0) return { kind: "open" };
  if (codes.some((code) => code === undefined)) return { kind: "checking" };
  // A gate that couldn't be read says nothing about approval: only known refusals close it.
  const refused = (code: string | null | undefined) => Boolean(code && (NOT_APPROVED_WORDS[code] || GATE_REASONS[code]));
  if (!codes.every(refused)) return { kind: "open" };
  const first = codes[0]!;
  // not_promoted is said of every run alike, so its sentence stands for all of them.
  if (first === "not_promoted" && codes.every((code) => code === first)) return { kind: "closed", text: NOT_APPROVED_WORDS[first] };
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
  return readinessFrom(gates.map((gate) => (gate.isLoading ? undefined : gateCode(gate.data, gate.error))));
}
