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
 * Whether the run's rules can be named by their labels: "labels" when the strategy version the run
 * used is the one that can be read, "changed" when the strategy has changed since, "unreadable"
 * when the run recorded no version or it couldn't be read, null while it is being read.
 */
export type RuleNamesStatus = "labels" | "changed" | "unreadable" | null;

const RuleNamesState = createContext<RuleNamesStatus>(null);

export function useRuleNamesStatus(): RuleNamesStatus {
  return useContext(RuleNamesState);
}

/**
 * Names the rules of one slot. Rule ids are unique within a slot only (Alpha and Universe may
 * both have `a1`), so a rule is looked up in its own slot's rules.
 */
export function useRuleName(slot: RuleSlot): RuleName {
  const labels = useContext(RuleLabels);
  return useCallback((id: string) => labels?.get(slot)?.get(id) ?? `rule ${id}`, [labels, slot]);
}

/**
 * Names a rule whose id may come from any of several slots. A stop in force is recorded with
 * the rule that set it, which is a Risk rule or the Execution rule whose order attached it, so
 * the label is used only when exactly one of those slots has a rule with that id.
 */
export function useRuleNameFrom(slots: readonly RuleSlot[]): RuleName {
  const labels = useContext(RuleLabels);
  const key = slots.join(",");
  return useCallback(
    (id: string) => {
      const found = key
        .split(",")
        .map((slot) => labels?.get(slot as RuleSlot)?.get(id))
        .filter((label): label is string => label != null);
      return found.length === 1 ? found[0] : `rule ${id}`;
    },
    [labels, key],
  );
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
  const status: RuleNamesStatus = !irId || !runHash || detail.isError
    ? "unreadable"
    : !detail.data
      ? null
      : detail.data.ir_content_hash !== runHash
        ? "changed"
        : isV3Document(detail.data.spec)
          ? "labels"
          : "unreadable";
  return (
    <RuleNamesState.Provider value={status}>
      <RuleLabels.Provider value={labels}>{children}</RuleLabels.Provider>
    </RuleNamesState.Provider>
  );
}
