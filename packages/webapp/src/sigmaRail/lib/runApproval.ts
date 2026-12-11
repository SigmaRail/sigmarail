/**
 * One run's approval for paper, read the same way on its run page and on Deploy (#949 point 1):
 * the gate serves every approval area with its sentence and next step (ADR 0103 rule 3), so Studio
 * rebuilds no rule from the records and reads no sentence (#957).
 */
import type { PromotionCheck, PromotionGateResult } from "../types";

/**
 * The gate's approval checks to show, or null: while it hasn't answered, when a check on the run
 * itself refused first (no checks), or when the sign-off records couldn't be read (not_promoted).
 */
export function approvalChecks(gate: PromotionGateResult | undefined): PromotionCheck[] | null {
  if (!gate?.checks?.length || gate.code === "not_promoted") return null;
  return gate.checks;
}

/** Every failing check's next step, each said once, in the gate's order; null when none fails. */
export function nextFromChecks(checks: PromotionCheck[] | null): string | null {
  const steps = [...new Set((checks ?? []).filter((check) => !check.passed).map((check) => check.next?.trim() ?? ""))].filter(Boolean);
  return steps.length ? steps.join(" ") : null;
}
