import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { fetchBacktestSpecDetail } from "../../api/backtests";
import { fetchSavedScreens } from "../../api/screens";
import { strategyPath, TAB_PATHS, type ChartOrigin } from "../../routes";
import { useLocaleHref } from "../TickerLink";

const WHEN = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

/** "7 Dec 2026, 15:30 by pat@example.com" or "… by a SigmaRail MCP agent". */
export function describeSave(at: string | null | undefined, source?: string | null, email?: string | null): string {
  const date = at ? new Date(at) : null;
  const when = date && !Number.isNaN(date.getTime()) ? WHEN.format(date) : "at an unknown time";
  const who = source === "mcp" ? "a SigmaRail MCP agent" : (email ?? (source ? `the ${source}` : null));
  return who ? `${when} by ${who}` : when;
}

/**
 * Where this chart was opened from (issue #473): "From strategy “RS leaders”, as saved
 * 7 Dec 2026, 15:30 by pat@example.com", with a link back. It reads only the address, so a
 * pasted link shows the same.
 */
export function ChartOriginBanner({ origin }: { origin: ChartOrigin }) {
  const localeHref = useLocaleHref();
  const strategyQuery = useQuery({
    queryKey: ["chart-origin-strategy", origin.kind === "strategy" ? origin.id : null],
    queryFn: () => fetchBacktestSpecDetail(origin.id),
    enabled: origin.kind === "strategy",
    staleTime: 60_000,
  });
  const screensQuery = useQuery({
    queryKey: ["saved-screens"],
    queryFn: fetchSavedScreens,
    enabled: origin.kind === "screen",
  });

  let label: string;
  let back: string;
  if (origin.kind === "strategy") {
    const detail = strategyQuery.data;
    const title = detail?.title;
    label = `From strategy ${title ? `“${title}”` : origin.id}`;
    const saved = detail?.last_saved;
    if (origin.revision && detail) {
      // There is no revision counter: a save is named by when and by whom it was made.
      label += saved?.content_hash?.startsWith(origin.revision)
        ? `, as saved ${describeSave(saved.at, saved.source, saved.user?.email)}`
        : ", as saved earlier (it has been saved again since)";
    }
    back = strategyPath(origin.id);
  } else {
    const saved = screensQuery.data?.screens.find((s) => String(s.id) === origin.id);
    label = `From screen ${saved ? `“${saved.name}”` : origin.id}`;
    back = `${TAB_PATHS.screens}?screen=${encodeURIComponent(origin.id)}`;
  }

  return (
    <div
      data-testid="chart-origin"
      className="flex flex-wrap items-center gap-2 border-b border-accent/30 bg-accent-soft px-4 py-1.5 text-[12px] text-ink"
    >
      <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span>
      <Link to={localeHref(back)} className="font-semibold text-accent hover:underline">
        {origin.kind === "strategy" ? "Back to the strategy" : "Back to the screen"}
      </Link>
    </div>
  );
}
