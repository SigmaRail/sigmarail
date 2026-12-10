/** Trading costs every backtest states (ADR 0007). No defaults: each field must be entered. */

export type RunCosts = {
  commission_per_share: number;
  commission_minimum: number;
  slippage_bps: number;
};

export type RunCostsDraft = Record<keyof RunCosts, string>;

/** `example` is a typical retail value, shown as the field's placeholder (#871); it is never a default. */
export const RUN_COST_FIELDS: { key: keyof RunCosts; label: string; max: number; step: string; example: string }[] = [
  { key: "commission_per_share", label: "Commission / share ($)", max: 1, step: "0.001", example: "0.005" },
  { key: "commission_minimum", label: "Min commission / order ($)", max: 1000, step: "0.01", example: "1" },
  { key: "slippage_bps", label: "Slippage (bps)", max: 1000, step: "0.5", example: "5" },
];

export const EMPTY_RUN_COSTS: RunCostsDraft = {
  commission_per_share: "",
  commission_minimum: "",
  slippage_bps: "",
};

/** Parse entered costs, or return the first problem as a message. */
export function parseRunCosts(draft: RunCostsDraft): { costs: RunCosts } | { error: string } {
  const out = {} as RunCosts;
  for (const { key, label, max } of RUN_COST_FIELDS) {
    const raw = String(draft[key] ?? "").trim();
    if (!raw) return { error: `Enter ${label.toLowerCase()}; use 0 for none.` };
    const value = Number(raw);
    if (!Number.isFinite(value) || value < 0 || value > max) {
      return { error: `${label} must be between 0 and ${max}.` };
    }
    out[key] = value;
  }
  return { costs: out };
}
