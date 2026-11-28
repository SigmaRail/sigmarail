import type { PipelineDocument, FilterTree } from "../strategy/StrategyDocument";
import type { CanonicalStrategyDocument } from "./CanonicalSlotsEditor";
import { filterTreesToIr } from "../../lib/filterTreeChips";

export type LegacyUniverseMigrationResult = {
  document: CanonicalStrategyDocument;
  report: string[];
};

/**
 * Copy only the explicit legacy screener filter into the canonical typed query.
 * The legacy document is never mutated; all non-Universe slots stay empty and
 * therefore remain visible as required authoring work in the new draft.
 */
export function migrateLegacyUniverseToCanonical(
  source: PipelineDocument,
  ruleId: string,
): LegacyUniverseMigrationResult | null {
  const universe = source.universe;
  if (!universe || universe.source !== "screener" || !Array.isArray(universe.screen) || universe.screen.length === 0) {
    return null;
  }
  const limit = universe.limit_per_day;
  if (!Number.isInteger(limit) || limit! < 1 || limit! > 5000) return null;

  const selected = Array.isArray(universe.select)
    ? universe.select.filter((field): field is string => typeof field === "string" && field.trim().length > 0)
    : [];
  const fields = [...new Set(["ticker", ...selected])];
  const where = filterTreesToIr(universe.screen as FilterTree[]);
  const name = source.strategy_name.trim() || "Migrated strategy";
  const document: CanonicalStrategyDocument = {
    schema_version: 2,
    expression_dialect_version: 3,
    slot_rules_version: 1,
    strategy_name: `${name} — canonical draft`,
    universe_query: {
      version: 1,
      from: "screener",
      select: fields,
      where,
      order_by: [{ field: "ticker", direction: "asc" }],
      limit_per_day: limit,
    },
    slots: {
      universe: {
        rules: [{
          id: ruleId,
          label: "Include screener results",
          priority: 0,
          once: false,
          once_scope: null,
          when: { type: "bool", value: true },
          then: [{ type: "include_candidate" }],
        }],
      },
      alpha: { rules: [] },
      portfolio: { rules: [] },
      risk: { rules: [], mode: null },
      execution: { rules: [] },
    },
  };
  return {
    document,
    report: [
      `${universe.screen.length} explicit legacy screener filter(s) copied into the typed Universe query expression.`,
      "The query now sorts by ticker ascending so capped results have deterministic ordering.",
      "Universe membership explicitly includes query results; Alpha, Portfolio, Risk, and Execution remain empty and must be authored before a run.",
    ],
  };
}
