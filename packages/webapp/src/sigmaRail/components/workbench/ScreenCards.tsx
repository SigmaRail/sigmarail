/**
 * The chart grid the Screener and Strategy → Universe share (#1142 item 7, #1197): a card per
 * result row, in the rows' order, and the List / Chart grid switch.
 */
import { useQueries } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import { fetchScreenSparklines } from "../../api/screens";
import type { ChartOrigin } from "../../routes";
import type { RankedRow } from "../../types";
import { fieldReading } from "../strategyV3/screenDocument";
import type { V3Authoring, V3Query } from "../strategyV3/v3Document";
import { MiniSparklineCard } from "./MiniSparklineCard";

export type ResultsView = "list" | "grid";

/**
 * Tickers per price-line request: a page of results (Show more adds 25), well under the server's
 * 100. A page asked for once isn't asked for again when Show more adds the next (#1197).
 */
const SPARKLINE_BATCH = 25;

/** Strategy → Universe keeps its view in the address as `results=grid` (#1197). */
export const RESULTS_VIEW_PARAM = "results";

/** `grid` in the address; anything else is the list. */
export function resultsViewOf(value: string | null | undefined): ResultsView {
  return value === "grid" ? "grid" : "list";
}

/** The fields a card reads for its price and rating, and the hint for one the query doesn't return. */
export interface CardFields {
  priceField: string | null;
  ratingField: string | null;
  absent: { price: string | null; rating: string | null };
}

export function cardFields(query: V3Query | null | undefined, authoring: V3Authoring | null | undefined): CardFields {
  const priceField = fieldReading(query, "close");
  const ratingField = fieldReading(query, "rs_rating");
  const titleOf = (name: string) => authoring?.fields.find((f) => f.ns === "row" && f.name === name)?.title ?? name;
  const hint = (name: string) => `Add the ${titleOf(name)} column in the list view to show it here.`;
  return {
    priceField,
    ratingField,
    absent: { price: priceField ? null : hint("close"), rating: ratingField ? null : hint("rs_rating") },
  };
}

/** List or chart grid; at a tablet's width each button is a fingertip target (40 px). */
export function ResultsViewSwitch({ view, onChange }: { view: ResultsView; onChange: (view: ResultsView) => void }) {
  return (
    <div data-testid="results-view-switch" className="flex shrink-0 items-center overflow-hidden rounded border border-line bg-surface-sunk">
      <Button type="button" onClick={() => onChange("list")} variant={view === "list" ? "secondary" : "ghost"} size="icon"
        className="h-10 w-10 rounded-none lg:h-8 lg:w-8" aria-label="List view" aria-pressed={view === "list"} title="List view">
        ☰
      </Button>
      <Button type="button" onClick={() => onChange("grid")} variant={view === "grid" ? "secondary" : "ghost"} size="icon"
        className="h-10 w-10 rounded-none lg:h-8 lg:w-8" aria-label="Chart grid view" aria-pressed={view === "grid"} title="Chart grid view">
        ⊞
      </Button>
    </div>
  );
}

/** A card per row, in the rows' order, reading the query's own fields. */
export function ScreenCards({
  rows,
  asOf,
  chartOrigin,
  open,
  fields,
  verdictOf,
  selectedTicker = null,
}: {
  rows: Record<string, unknown>[];
  asOf: string;
  chartOrigin: ChartOrigin | null;
  open: (ticker: string) => void;
  fields: CardFields;
  /** A row's verdict on the session (#1197); without it, cards carry no Included/Excluded mark. */
  verdictOf?: (row: Record<string, unknown>) => boolean | null;
  /** The card last opened in the quick look. */
  selectedTicker?: string | null;
}) {
  const { priceField, ratingField, absent } = fields;
  const tickers = [...new Set(rows.map((row) => String(row.ticker ?? "").trim().toUpperCase()).filter(Boolean))];
  const batches: string[][] = [];
  for (let i = 0; i < tickers.length; i += SPARKLINE_BATCH) batches.push(tickers.slice(i, i + SPARKLINE_BATCH));
  const sparklines = useQueries({
    queries: batches.map((batch) => ({
      queryKey: ["screen-sparklines", asOf, batch],
      queryFn: () => fetchScreenSparklines(batch, asOf),
      enabled: Boolean(asOf),
      staleTime: 600_000,
    })),
  });
  // Each card reads the request its ticker was in.
  const batchOf = new Map(tickers.map((ticker, i) => [ticker, sparklines[Math.floor(i / SPARKLINE_BATCH)]!]));
  return (
    <div data-testid="screen-cards" className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))" }}>
      {rows.map((row, idx) => {
        const ticker = String(row.ticker ?? "").trim().toUpperCase();
        const lines = batchOf.get(ticker);
        const card: RankedRow = {
          ...(row as RankedRow),
          ticker,
          close: priceField ? ((row[priceField] as number | null | undefined) ?? null) : null,
          rs_rating: ratingField ? ((row[ratingField] as number | null | undefined) ?? null) : null,
        };
        return (
          <MiniSparklineCard
            key={`${ticker}-${idx}`}
            row={card}
            rank={idx + 1}
            sparkline={lines?.data?.series[ticker] ?? []}
            sparklineLoading={lines?.isLoading ?? false}
            sparklineError={lines?.error instanceof Error ? lines.error.message : null}
            onClick={() => open(ticker)}
            tickerLink={{ asOf, from: chartOrigin, title: `${ticker} summary for ${asOf}; open in a new tab for the full chart`, onOpen: open }}
            absent={absent}
            verdict={verdictOf ? verdictOf(row) : null}
            selected={selectedTicker === ticker}
          />
        );
      })}
    </div>
  );
}
