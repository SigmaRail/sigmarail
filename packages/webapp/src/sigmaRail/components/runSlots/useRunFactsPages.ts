import { useInfiniteQuery } from "@tanstack/react-query";

import { fetchRunFacts, type RunFacts, type RunFactsView } from "../../api/runFacts";
import type { SlotRow } from "./runSlotModel";

export type RunFactsPage = RunFacts & {
  /** The overview rows for the same sessions, when the tab asked for them. */
  overviewRows?: Array<Record<string, unknown>>;
  /** The overview request failed: the slot's own rows still show (#330). */
  overviewFailed?: boolean;
};

/**
 * One view of a run, a page of sessions at a time (#330, #418): the reader decodes the whole
 * record per call, so a tab loads one page and the person asks for the next.
 */
export function useRunFactsPages(runId: string, view: RunFactsView, withOverview = false) {
  const query = useInfiniteQuery({
    queryKey: ["run-facts-pages", runId, view, withOverview],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }): Promise<RunFactsPage> => {
      const page = await fetchRunFacts({ run: runId, view, cursor: pageParam ?? undefined });
      if (!withOverview || !page.from || !page.to) return page;
      try {
        const overview = await fetchRunFacts({ run: runId, view: "overview", from: page.from, to: page.to });
        return { ...page, overviewRows: overview.rows };
      } catch {
        return { ...page, overviewFailed: true };
      }
    },
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: Boolean(runId),
    staleTime: 5 * 60_000,
    retry: false,
  });
  const pages = query.data?.pages ?? [];
  const first = pages[0];
  const last = pages[pages.length - 1];
  return {
    query,
    pages,
    rows: pages.flatMap((p) => p.rows) as SlotRow[],
    overviewRows: pages.flatMap((p) => p.overviewRows ?? []),
    overviewFailed: pages.some((p) => p.overviewFailed),
    sessionsTotal: first?.sessions_total ?? 0,
    loadedFrom: first?.from ?? null,
    loadedTo: last?.to ?? null,
    failure: first?.failure ?? null,
  };
}
