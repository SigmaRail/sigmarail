import { createContext, useContext, useMemo, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";

import { fetchBacktestSpecDetail } from "../../api/backtests";
import { isV3Document, type V3Document } from "../strategyV3/v3Document";

/** A rule as a person reads it: its label when known, else "rule <id>" (#536). */
export type RuleName = (id: string) => string;

const fallback: RuleName = (id) => `rule ${id}`;
const RuleNames = createContext<RuleName>(fallback);

export function useRuleName(): RuleName {
  return useContext(RuleNames);
}

/** Each rule's label by id, across the five slots. */
export function ruleLabels(doc: V3Document): Map<string, string> {
  const risk = "rules" in doc.risk ? doc.risk.rules : [];
  const rules = [...doc.universe.rules, ...doc.alpha.rules, ...doc.portfolio.rules, ...risk, ...doc.execution.rules];
  return new Map(rules.filter((r) => r.label?.trim()).map((r) => [r.id, r.label.trim()]));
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
  const name = useMemo<RuleName>(() => {
    const data = detail.data;
    if (!data || !runHash || data.ir_content_hash !== runHash || !isV3Document(data.spec)) return fallback;
    const labels = ruleLabels(data.spec);
    return (id) => labels.get(id) ?? fallback(id);
  }, [detail.data, runHash]);
  return <RuleNames.Provider value={name}>{children}</RuleNames.Provider>;
}
