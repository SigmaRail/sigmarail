import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { fetchBacktestSpecDetail } from "../../api/backtests";
import { fetchSavedScreens } from "../../api/screens";
import { strategyPath, TAB_PATHS, type ChartOrigin } from "../../routes";
import { useLocaleHref } from "../TickerLink";

/**
 * Where this chart was opened from (issue #473): "From strategy RS leaders, saved version
 * 3f2a91c0", with a link back. It reads only the address, so a pasted link shows the same.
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
    const title = strategyQuery.data?.title;
    label = `From strategy ${title ? `“${title}”` : origin.id}`;
    if (origin.revision) label += `, saved version ${origin.revision.slice(0, 8)}`;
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
