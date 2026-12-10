import { ApiError } from "../api/httpErrors";
import type { BacktestRunSummary, LocalLiveRuntime, PromotionGateResult } from "../types";

/**
 * Whether a run's strategy can be deployed here, said first, before any account field (#869).
 * Paper only, and only Trade at the open, on a server with the runtime controls on: the
 * Architect's domain-truth verdict on #869 gives each case's words.
 */
export type DeployVerdict =
  | { kind: "checking"; text: string }
  | { kind: "can_deploy"; text: string }
  | { kind: "controls_off"; text: string }
  | { kind: "at_close"; text: string }
  | { kind: "gate_failed"; text: string };

const CAN_DEPLOY = "This strategy trades at the open. You can run it on a paper account.";
const CONTROLS_OFF = "Paper deployment isn't turned on for this server. Backtests work as usual.";
const AT_CLOSE = "This strategy trades at the close. Paper trading at the close isn't available yet; backtests work.";

/** Each gate refusal's reason in plain words; never the server's code, field names or record numbers. */
const GATE_REASONS: Record<string, string> = {
  job_not_done: "it hasn't finished",
  not_found: "it wasn't found",
  ir_mismatch: "it belongs to a different strategy",
  approval_run_without_snapshot: "it has no saved copy of its strategy",
  run_strategy_hash_missing: "it didn't record which version of the strategy it ran",
  run_snapshot_mismatch: "the strategy it ran differs from the copy saved with it",
};

function gateCode(gate: PromotionGateResult | undefined, error: unknown): string | null {
  if (gate && !gate.ok) return gate.code ?? "";
  if (error instanceof ApiError) return error.code ?? "";
  return error ? "" : null;
}

export function deployVerdict({
  run,
  runtime,
  gate,
  gateError,
  gateLoading,
}: {
  run: BacktestRunSummary;
  runtime: LocalLiveRuntime | undefined;
  gate: PromotionGateResult | undefined;
  gateError: unknown;
  gateLoading: boolean;
}): DeployVerdict {
  if (run.schedule?.decide === "at_close") return { kind: "at_close", text: AT_CLOSE };
  if (gateLoading) return { kind: "checking", text: "Checking whether this run can approve a deployment…" };
  const code = gateCode(gate, gateError);
  if (code === "live_schedule_not_built") return { kind: "at_close", text: AT_CLOSE };
  if (code !== null) {
    const reason = GATE_REASONS[code] ?? "it didn't pass the deployment check";
    return {
      kind: "gate_failed",
      text: `This run can't approve a deployment: ${reason}. Run a new backtest of this strategy and choose that run.`,
    };
  }
  if (!runtime?.enabled) return { kind: "controls_off", text: CONTROLS_OFF };
  return { kind: "can_deploy", text: CAN_DEPLOY };
}
