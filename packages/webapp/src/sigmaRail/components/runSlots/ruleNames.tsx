import { createContext, useCallback, useContext, useMemo, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";

import { fetchBacktestSpecDetail } from "../../api/backtests";
import { isV3Document, type V3Document } from "../strategyV3/v3Document";

export type RuleSlot = "universe" | "alpha" | "portfolio" | "risk" | "execution";

/** A rule as a person reads it: its label when known, else "rule <id>" (#536). */
export type RuleName = (id: string) => string;

type Labels = Map<RuleSlot, Map<string, string>>;

const RuleLabels = createContext<Labels | null>(null);

/**
 * Names the rules of one slot. Rule ids are unique within a slot only (Alpha and Universe may
 * both have `a1`), so a rule is looked up in its own slot's rules.
 */
export function useRuleName(slot: RuleSlot): RuleName {
  const labels = useContext(RuleLabels);
  return useCallback((id: string) => labels?.get(slot)?.get(id) ?? `rule ${id}`, [labels, slot]);
}

/** Each slot's rule labels by id. */
export function ruleLabels(doc: V3Document): Labels {
  const bySlot: Array<[RuleSlot, V3Document["alpha"]["rules"]]> = [
    ["universe", doc.universe.rules],
    ["alpha", doc.alpha.rules],
    ["portfolio", doc.portfolio.rules],
    ["risk", "rules" in doc.risk ? doc.risk.rules : []],
    ["execution", doc.execution.rules],
  ];
  return new Map(
    bySlot.map(([slot, rules]) => [slot, new Map(rules.filter((r) => r.label?.trim()).map((r) => [r.id, r.label.trim()]))]),
  );
}

/**
 * Names the run's rules by their labels. The run record holds rule ids only, and only the
 * strategy's current version can be read, so labels are used when that version is the one the
 * run ran (same content hash); otherwise a rule reads "rule <id>" rather than a label that may
 * have changed since.
 */
export function RunRuleNames({ irId, runHash, children }: { irId?: string | null; runHash?: string | null; children: ReactNode }) {
  const detail = useQuery({
    queryKey: ["backtest-spec-detail", irId],
    queryFn: () => fetchBacktestSpecDetail(String(irId)),
    enabled: Boolean(irId && runHash),
    staleTime: 60_000,
  });
  const labels = useMemo<Labels | null>(() => {
    const data = detail.data;
    if (!data || !runHash || data.ir_content_hash !== runHash || !isV3Document(data.spec)) return null;
    return ruleLabels(data.spec);
  }, [detail.data, runHash]);
  return <RuleLabels.Provider value={labels}>{children}</RuleLabels.Provider>;
}
