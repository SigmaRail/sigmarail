import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useLocation } from "react-router-dom";

import { fetchStockSummary, fetchWholeHistory } from "../../api/stockSummary";
import type { ChartRangePreset } from "../../lib/chartSettings";
import { parseChartOrigin } from "../../routes";
import { ChartOriginBanner } from "../workbench/ChartOriginBanner";

import { candles, fromSummary } from "./fromSummary";
import { StockSnapshot, type StockSnapshotProps } from "./StockSnapshot";

type Props = Pick<StockSnapshotProps, "ticker" | "onTicker" | "onDate"> & {
  /** The date asked for, as an ISO date; null is the stock's latest session. */
  date: string | null;
};

/** One stock's page. It opens on the first request's bars; only the chart's ALL range asks for the rest (ADR 0069). */
export function StockPage({ ticker, date, onTicker, onDate }: Props) {
  const location = useLocation();
  const origin = useMemo(() => parseChartOrigin(new URLSearchParams(location.search).get("from")), [location.search]);
  const client = useQueryClient();
  const [range, setRange] = useState<ChartRangePreset | null>(null);

  const page = useQuery({
    queryKey: ["stock-summary", ticker, date],
    queryFn: ({ signal }) => fetchStockSummary({ ticker, asOfDate: date, signal }),
  });
  const summary = page.data;
  const session = summary?.asOfDate ?? null;
  const firstBars = summary?.bars;
  // The chart closes with its bars, and says its range again when it next opens.
  if (!firstBars && range) setRange(null);

  const wantsAll = range === "ALL" && summary?.hasEarlierBars === true;
  const history = useQuery({
    queryKey: ["stock-whole-history", ticker, session],
    queryFn: ({ signal }) => fetchWholeHistory({ ticker, asOfDate: session, signal }),
    enabled: wantsAll,
  });
  // One reference until the bars change: the chart is rebuilt when it is given another.
  const bars = history.data ?? firstBars;
  const drawn = useMemo(() => (bars ? candles(bars) : null), [bars]);

  /** A request that never answers is dropped first, or asking again would only wait for it. */
  const askAgain = async (queryKey: QueryKey) => {
    await client.cancelQueries({ queryKey, exact: true });
    await client.refetchQueries({ queryKey, exact: true });
  };
  const missing = page.isFetching ? ({ status: "loading" } as const) : ({ status: "failed", error: null } as const);
  const served = fromSummary(summary, page.isFetching);

  return (
    <div data-testid="charts-workspace" className="flex min-w-0 flex-col gap-3 p-4">
      {origin ? <ChartOriginBanner origin={origin} /> : null}
      <StockSnapshot
        {...served}
        problem={!summary && !page.isFetching ? { kind: "failed", error: page.error } : served.problem}
        ticker={ticker}
        date={date ?? session ?? ""}
        prices={drawn ? { status: "ready", data: drawn } : missing}
        earlierPrices={!wantsAll || history.data ? null : history.isError && !history.isFetching ? "failed" : "loading"}
        onTicker={onTicker}
        onDate={onDate}
        onRange={(next) => {
          setRange(next);
          if (next === "ALL" && history.isError) void history.refetch();
        }}
        onRetry={(what) => void askAgain(what === "earlierPrices" ? ["stock-whole-history", ticker, session] : ["stock-summary", ticker, date])}
      />
    </div>
  );
}
