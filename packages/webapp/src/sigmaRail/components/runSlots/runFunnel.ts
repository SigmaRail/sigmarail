/**
 * The run as a funnel (issue #439): per session, the rows the Universe query returned, the
 * Universe members, the Alpha picks, what Portfolio took, and the positions held after the
 * session closed. Every number is counted from the run's record through runFacts (ADR 0061
 * rule 4): the overview view's counts and account, and the portfolio view's decisions.
 */
import { portfolioSessionSummary, type SlotRow } from "./runSlotModel";

export type FunnelStage = "rows" | "members" | "picks" | "taken" | "held";

export const FUNNEL_STAGES: Array<{ key: FunnelStage; label: string; note: string }> = [
  { key: "rows", label: "Universe rows", note: "rows the Universe query returned" },
  { key: "members", label: "Members", note: "rows the Universe rules kept" },
  { key: "picks", label: "Alpha picks", note: "tickers an Alpha rule gave a new insight" },
  { key: "taken", label: "Taken or held", note: "candidates Portfolio added, increased, retargeted or kept" },
  { key: "held", label: "Positions", note: "positions held after the session closed" },
];

export type FunnelSession = { session: string; skipped: string | null } & Record<FunnelStage, number | null>;

const count = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** One funnel row per session, joining the overview row and the portfolio row of the same session. */
export function funnelSessions(portfolioRows: SlotRow[], overviewRows: Array<Record<string, unknown>>): FunnelSession[] {
  const overview = new Map(overviewRows.map((r) => [String(r.session), r]));
  return portfolioRows.map((row) => {
    const o = overview.get(row.session);
    const counts = (o?.counts ?? null) as Record<string, unknown> | null;
    const account = (o?.account ?? null) as Record<string, unknown> | null;
    const skipped = row.skipped ?? (typeof o?.skipped === "string" ? o.skipped : null);
    const portfolio = portfolioSessionSummary(row);
    const decided = !skipped;
    return {
      session: row.session,
      skipped,
      rows: decided ? count(counts?.universe_rows) : null,
      members: decided ? count(counts?.universe_members) : null,
      picks: decided ? count(counts?.alpha_matched) : null,
      taken: decided && row.allocation ? portfolio.outcomes.taken + portfolio.outcomes.held : null,
      held: count(account?.positions),
    };
  });
}

export type FunnelSummary = {
  /** Sessions that decided something and so count towards the averages. */
  sessions: number;
  stages: Array<{ key: FunnelStage; label: string; note: string; average: number | null; ofPrevious: number | null }>;
};

/** The average of each stage over the sessions that decided, and each as a share of the stage before. */
export function funnelSummary(sessions: FunnelSession[]): FunnelSummary {
  const decided = sessions.filter((s) => !s.skipped);
  let previous: number | null = null;
  const stages = FUNNEL_STAGES.map((stage) => {
    const values = decided.map((s) => s[stage.key]).filter((v): v is number => v != null);
    const average = values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
    const ofPrevious = average != null && previous != null && previous > 0 ? average / previous : null;
    previous = average;
    return { ...stage, average, ofPrevious };
  });
  return { sessions: decided.length, stages };
}
