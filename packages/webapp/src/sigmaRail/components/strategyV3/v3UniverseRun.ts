/**
 * Membership after the Universe rules, from the strategy's latest run of this exact revision
 * (#750 data amendment). The live Universe readers run the query only; until a live evaluator
 * exists (#812), only a run's record says which rows the rules kept. A run of any other
 * revision, or a document with unsaved edits, matches nothing, so nothing is claimed.
 */
import { useQuery } from "@tanstack/react-query";
import { fetchBacktestRuns } from "../../api/backtests";
import { fetchRunFacts } from "../../api/runFacts";
import type { AfterRulesMatch } from "../../api/universeAfterRules";
import type { UniverseTrace } from "../runSlots/runSlotModel";

/** The saved revision the page shows: the strategy and its content hash. */
export type SavedRevision = { irId: string; hash: string };

export type MatchingRun = { runId: string; start: string | null; end: string | null };

/** At most this many overview pages are read for the chart (each is a page of sessions). */
const MAX_PAGES = 40;

/** The latest finished run of exactly this revision, or null. */
export function useMatchingRun(revision: SavedRevision | null) {
  return useQuery({
    queryKey: ["backtest-runs", "v3-universe-matching", revision?.irId ?? null, revision?.hash ?? null],
    enabled: Boolean(revision),
    staleTime: 60_000,
    retry: false,
    queryFn: async (): Promise<MatchingRun | null> => {
      const runs = await fetchBacktestRuns({ irId: revision!.irId, irContentHash: revision!.hash, status: "done", limit: 1 });
      const run = runs.find((r) => r.ir_content_hash === revision!.hash && (r.status ?? "done") === "done");
      return run ? { runId: run.run_id, start: run.period_start ?? null, end: run.period_end ?? null } : null;
    },
  });
}

/**
 * Members after the rules from the run's overview counts, keyed by **data date**: the screen
 * date the decision read (`data_through`), which is the date the page's query rows are for.
 * A run's own session is the decision session, a session later when trading at the open.
 */
export type RunMemberCounts = { counts: Map<string, number>; sessionOf: Map<string, string> };

export function useRunMemberCounts(runId: string | null) {
  return useQuery({
    queryKey: ["v3-universe-run-members", runId],
    enabled: Boolean(runId),
    staleTime: 5 * 60_000,
    retry: false,
    queryFn: async (): Promise<RunMemberCounts> => {
      const counts = new Map<string, number>();
      const sessionOf = new Map<string, string>();
      let cursor: string | undefined;
      for (let page = 0; page < MAX_PAGES; page++) {
        const facts = await fetchRunFacts({ run: runId!, view: "overview", cursor });
        for (const row of facts.rows) {
          if (typeof row.skipped === "string") continue;
          const members = (row.counts as Record<string, unknown> | null | undefined)?.universe_members;
          const dataDate = typeof row.data_through === "string" ? row.data_through.slice(0, 10) : null;
          if (!dataDate || typeof members !== "number" || !Number.isFinite(members)) continue;
          counts.set(dataDate, members);
          sessionOf.set(dataDate, String(row.session));
        }
        if (!facts.next_cursor) break;
        cursor = facts.next_cursor;
      }
      return { counts, sessionOf };
    },
  });
}

/** A row's outcome: included or not, and every rule that matched it with an effect (ADR 0097 rule 4). */
export type RowVerdict = { included: boolean; matched: AfterRulesMatch[] };

/** The rules a run's trace records as matched with at least one effect, with those effects. */
export function matchedRules(trace: UniverseTrace): AfterRulesMatch[] {
  return (trace.rules ?? [])
    .filter((r) => r.status === "matched" && (r.effects ?? []).length > 0)
    .map((r) => ({ id: String(r.id), effects: (r.effects ?? []).map((e) => String(e.kind)) }));
}

/**
 * Each row's outcome in the run on one decision session. Null when the run didn't decide that
 * session.
 */
export function useRunUniverseSession(runId: string | null, session: string | null) {
  return useQuery({
    queryKey: ["v3-universe-run-session", runId, session],
    enabled: Boolean(runId && session),
    staleTime: 5 * 60_000,
    retry: false,
    queryFn: async (): Promise<Map<string, RowVerdict> | null> => {
      const facts = await fetchRunFacts({ run: runId!, view: "universe", from: session!, to: session! });
      const row = facts.rows.find((r) => String(r.session) === session);
      if (!row || typeof row.skipped === "string") return null;
      const traces = (Array.isArray(row.traces) ? row.traces : []) as UniverseTrace[];
      if (!traces.length) return null;
      const verdicts = new Map<string, RowVerdict>();
      for (const t of traces) {
        const included = Boolean(t.included);
        verdicts.set(String(t.symbol).toUpperCase(), { included, matched: matchedRules(t) });
      }
      return verdicts;
    },
  });
}
