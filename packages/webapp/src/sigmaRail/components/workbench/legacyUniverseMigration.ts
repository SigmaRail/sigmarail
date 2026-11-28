import type { PipelineDocument, FilterTree } from "../strategy/StrategyDocument";
import type { CanonicalStrategyDocument } from "./CanonicalSlotsEditor";
import type { UniverseQueryV1 } from "../../types";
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
  savedQuery?: UniverseQueryV1 | null,
): LegacyUniverseMigrationResult | null {
  const universe = source.universe;
  if (!universe || universe.source !== "screener") {
    return null;
  }
  // The compiled query is the executable source for legacy strategies. Prefer it whenever
  // available so migration cannot drop computed fields, joins, post-filters, SQL predicates,
  // or the authored ordering that affects capped membership. The older PipelineDocument
  // does not encode all of those query properties.
  const exactQuery = savedQuery && isUsableSavedQuery(savedQuery)
    ? structuredClone(savedQuery)
    : null;
  const limit = universe.limit_per_day;
  const legacyFilters = Array.isArray(universe.screen) ? universe.screen as FilterTree[] : [];
  if (!exactQuery && (!Number.isInteger(limit) || limit! < 1 || limit! > 5000 || legacyFilters.length === 0)) return null;

  const selected = Array.isArray(universe.select)
    ? universe.select.filter((field): field is string => typeof field === "string" && field.trim().length > 0)
    : [];
  const fields = [...new Set(["ticker", ...selected])];
  const where = filterTreesToIr(legacyFilters);
  const name = source.strategy_name.trim() || "Migrated strategy";
  const document: CanonicalStrategyDocument = {
    schema_version: 2,
    expression_dialect_version: 3,
    slot_rules_version: 1,
    strategy_name: `${name} — canonical draft`,
    universe_query: exactQuery ?? {
      version: 1,
      from: "screener",
      select: fields,
      where,
      // Do not invent a ranking or alter capped membership during a migration. The query
      // service applies its documented deterministic tie-breakers when no order is authored.
      order_by: [],
      limit_per_day: limit!,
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
      `${legacyFilters.length} explicit legacy screener filter(s) copied into the typed Universe query expression.`,
      ...(exactQuery ? ["The exact saved executable query was retained, including selected fields, ordering, joins, and query expressions."] : ["No ranking was added during migration; the query retains only the ordering explicitly present in its source document."]),
      "Universe membership explicitly includes query results; Alpha, Portfolio, Risk, and Execution remain empty and must be authored before a run.",
    ],
  };
}

/**
 * Create an explicit canonical draft when a saved strategy has an executable
 * Universe query but no recoverable authored PipelineDocument. This keeps the
 * compiled query intact while deliberately leaving every other slot empty.
 */
export function migrateCompiledUniverseQueryToCanonical(
  strategyName: string,
  ruleId: string,
  savedQuery?: UniverseQueryV1 | null,
): LegacyUniverseMigrationResult | null {
  if (!savedQuery || !isUsableSavedQuery(savedQuery)) return null;
  const exactQuery = structuredClone(savedQuery);
  const name = strategyName.trim() || "Migrated strategy";
  return {
    document: {
      schema_version: 2,
      expression_dialect_version: 3,
      slot_rules_version: 1,
      strategy_name: `${name} — canonical draft`,
      universe_query: exactQuery,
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
    },
    report: [
      "The exact compiled Universe query was copied into the canonical draft, including its typed predicate, selected fields, computed fields, ordering, joins, and query limits.",
      "Universe membership explicitly includes query results. Alpha, Portfolio, Risk, and Execution remain empty and must be authored before a run.",
      "No other compiled slot behavior was inferred or migrated.",
    ],
  };
}

function isUsableSavedQuery(query: UniverseQueryV1): boolean {
  return Array.isArray(query.select)
    && query.select.length > 0
    && Number.isInteger(query.limit_per_day)
    && Number(query.limit_per_day) >= 1
    && Number(query.limit_per_day) <= 5000
    && ((query.where && typeof query.where === "object")
      || (typeof query.where_sql === "string" && query.where_sql.trim().length > 0));
}
