/**
 * Membership over time — the screen's member count per day, with the from-to window.
 *
 * Extracted from the strategy card so the **screener** can show the same chart instead of only
 * the strategy view. The range summary is one server-side aggregate (`GROUP BY date, count()`),
 * so this only owns the window, the query and the chart.
 *
 * A click on the chart picks a date — the caller decides what follows it (the card pins its
 * as-of list, the screener moves its evaluation date).
 */

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type ComponentProps } from "react";
import { fetchUniverseRangeSummary, fetchUniverseSectorRangeSummary } from "../../api/screens";
import { AS_OF_RANGE_QUERY } from "../../lib/asOfRangeQuery";
import { ownChartHeight } from "../../lib/chartHeight";
import { RANGE_PRESETS, clampWindow, membershipHistoryStart, presetWindow } from "../../lib/rangePresets";
import type { UniverseQueryV1, UniverseRangeSummary } from "../../types";
import { ProbeRangeChart } from "../ProbeRangeChart";
import { MembershipPriceChart, PRICE_CHART_HEIGHT_KEY } from "./MembershipPriceChart";
import { SectorMembershipAreaChart } from "./SectorMembershipAreaChart";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { PanelState, UpdatingBadge } from "../PanelState";
import type { PlaceShows } from "../strategyV3/LookBackProblems";
import { formatDateRange, formatNumber } from "../../lib/format";

interface MembershipOverTimeProps {
  /** The screen being charted — only its `where` matters (the summary leans the spec itself). */
  spec?: UniverseQueryV1;
  /**
   * Loads the window's summary instead of the schema 2 screen endpoints — the version 3
   * Universe tab passes its query's history here (issue #193). `rangeKey` identifies it.
   */
  fetchRange?: (window: { start_date: string; end_date: string }) => Promise<UniverseRangeSummary>;
  rangeKey?: unknown;
  /** Anchor: the latest date in the screen. */
  asOf: string;
  /** Window start to begin with (falls back to `asOf` − 1y). */
  startDate?: string;
  onHoverDate?: (date: string | null) => void;
  /** A click on the chart picks a date for the caller's list. */
  onPickDate?: (date: string) => void;
  height?: number;
  /** Include a server-aggregated 100% stacked sector composition history. */
  showSectorComposition?: boolean;
  /**
   * The ticker selected in the results below. When set, membership is drawn under that
   * ticker's price chart on one time scale (#240), instead of on its own.
   */
  priceTicker?: string | null;
  /** Opens the stock review of the charted ticker (shown with the price chart). */
  onOpenTicker?: (ticker: string) => void;
  /** The date the results below are for, marked on the price chart (#255). */
  markDate?: string | null;
  /** The member line's legend name on the sector chart. */
  memberLabel?: string;
  /** A second member line on the sector chart, by date (#750: members after the rules). */
  afterRules?: ComponentProps<typeof SectorMembershipAreaChart>["afterRules"];
  /** Told the chart's window whenever it changes, so a second series can ask for the same one (#812). */
  onWindowChange?: (window: { start_date: string; end_date: string }) => void;
  /**
   * The page's window, when the page keeps it (#1143: the condition charts' period). With it,
   * choosing a window here tells `onWindowChoose` and the chart follows the page.
   */
  window?: { from: string; to: string } | null;
  onWindowChoose?: (window: { from: string; to: string }) => void;
  /**
   * What this place shows, given its request's failure or null (the page's one rule, #1409).
   * Anything but its own with no failure sends no request.
   */
  shows?: (error: unknown) => PlaceShows;
}

export function MembershipOverTime({
  spec,
  fetchRange,
  rangeKey,
  asOf,
  startDate,
  onHoverDate,
  onPickDate,
  height = 140,
  showSectorComposition = false,
  priceTicker,
  onOpenTicker,
  markDate,
  memberLabel,
  afterRules,
  onWindowChange,
  window: pageWindow = null,
  onWindowChoose,
  shows,
}: MembershipOverTimeProps) {
  // A caller may not have a strategy's evaluation start; default to the last year so the window
  // is always valid (and cheap — the full history is one click away via `Max`).
  const defaultFrom = membershipHistoryStart(asOf, startDate);
  /** Earliest session the service can serve — what `Max` should reach for. */
  const rangeFloor = useQuery({
    ...AS_OF_RANGE_QUERY,
  }).data?.slice(-1)[0];

  const [ownFrom, setRangeFrom] = useState(defaultFrom);
  const [ownTo, setRangeTo] = useState(asOf);
  const rangeFrom = pageWindow?.from ?? ownFrom;
  const rangeTo = pageWindow?.to ?? ownTo;

  useEffect(() => {
    setRangeFrom(defaultFrom);
    setRangeTo(asOf);
  }, [defaultFrom, asOf]);

  useEffect(() => {
    if (rangeFrom && rangeTo) onWindowChange?.({ start_date: rangeFrom, end_date: rangeTo });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rangeFrom, rangeTo]);

  /** Normalise every window change (the only thing to fix is an inverted pair — no width cap). */
  const applyWindow = (from: string, to: string) => {
    const window = clampWindow(from, to);
    if (onWindowChoose) {
      onWindowChoose(window);
      return;
    }
    setRangeFrom(window.from);
    setRangeTo(window.to);
  };

  const liveSpecKey = JSON.stringify(spec?.where ?? null);
  const rangeQuery = useQuery({
    queryKey: fetchRange
      ? ["universe-membership-range-custom", rangeKey, rangeFrom, rangeTo]
      : ["universe-membership-range", spec?.where, rangeFrom, rangeTo, showSectorComposition],
    queryFn: () =>
      fetchRange
        ? fetchRange({ start_date: rangeFrom, end_date: rangeTo })
        : showSectorComposition
          ? fetchUniverseSectorRangeSummary({ spec: spec!, start_date: rangeFrom, end_date: rangeTo })
          : fetchUniverseRangeSummary({ spec: spec!, start_date: rangeFrom, end_date: rangeTo }),
    enabled: Boolean((fetchRange || spec) && rangeFrom && rangeTo) && (shows?.(null).kind ?? "own") === "own",
    staleTime: 0,
    placeholderData: (prev) => prev,
  });

  const dates = rangeQuery.data?.dates ?? [];
  const memberCounts = rangeQuery.data?.member_counts ?? [];
  const failure = rangeQuery.data ? null : rangeQuery.error;
  const place: PlaceShows = shows?.(failure) ?? { kind: failure ? "failed" : "own" };
  const waiting = place.kind === "waits" ? place.message : null;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] text-ink-muted">
        <span className="inline-flex flex-wrap items-center gap-1">
          {RANGE_PRESETS.map((preset) => (
            <Button
              key={preset.id}
              type="button"
              onClick={() => {
                // Fixed spans must keep their requested duration. A late or incomplete
                // availability-floor response can otherwise clamp 2Y back to the end date.
                const floor = preset.id === "MAX" ? rangeFloor : undefined;
                const window = presetWindow(preset.id, rangeTo || asOf, floor);
                if (window) applyWindow(window.from, window.to);
              }}
              variant="outline"
              size="sm"
              className="h-7 px-1.5 text-[10px] text-ink-muted"
              title={`${preset.label} back from ${rangeTo || asOf}`}
            >
              {preset.label}
            </Button>
          ))}
        </span>
        <label className="inline-flex items-center gap-1">
          from
          <Input
            type="date"
            value={rangeFrom}
            max={rangeTo || undefined}
            onChange={(e) => applyWindow(e.target.value, rangeTo)}
            className="h-7 w-auto min-w-0 px-1 py-0.5 text-[10px]"
          />
        </label>
        <label className="inline-flex items-center gap-1">
          to
          <Input
            type="date"
            value={rangeTo}
            min={rangeFrom || undefined}
            onChange={(e) => applyWindow(rangeFrom, e.target.value)}
            className="h-7 w-auto min-w-0 px-1 py-0.5 text-[10px]"
          />
        </label>
        <UpdatingBadge active={rangeQuery.isFetching && Boolean(rangeQuery.data)} />
      </div>

      {!asOf && <PanelState size="inline" status={{ kind: "empty", text: "Pick a date to see the membership history." }} />}
      {waiting != null ? (
        <PanelState size="inline" testId="membership-error" status={{ kind: "refused", message: waiting }} />
      ) : place.kind === "failed" ? (
        <PanelState
          size="inline"
          testId="membership-error"
          status={{
            kind: "failed",
            what: "the membership history",
            error: rangeQuery.error,
            retrying: rangeQuery.isFetching,
            onRetry: () => void rangeQuery.refetch(),
          }}
        />
      ) : null}
      {asOf && (place.kind === "loading" || (place.kind === "own" && !rangeQuery.data)) ? (
        // Holds the chart's space while the history loads, so the results below don't move (#548).
        <div
          data-testid="membership-chart-reserve"
          aria-busy="true"
          // The chart's height plus the summary line above it, and the sector chart's title row.
          style={{
            height: priceTicker
              ? ownChartHeight(PRICE_CHART_HEIGHT_KEY) + 40
              : height + (showSectorComposition ? 40 : 20),
          }}
        >
          <PanelState size="inline" testId="membership-loading" status={{ kind: "loading", what: "the membership history" }} />
        </div>
      ) : null}
      {rangeQuery.data && place.kind === "own" && (
        <>
          <p data-testid="membership-summary" className="text-[10px] text-ink-muted">
            {/* Plain words, naming the line as its legend does (#810 review); values by the shared helper (#1003). */}
            Average {formatNumber(rangeQuery.data.summary?.avg_members_per_day, { digits: 1 })} {(memberLabel ?? "Members").toLowerCase()} ·{" "}
            {formatNumber(rangeQuery.data.summary?.points ?? rangeQuery.data.summary?.trading_days ?? dates.length)}
            {rangeQuery.data.summary?.sampled ? ` of ${formatNumber(rangeQuery.data.summary.trading_days)}` : ""} sessions shown ·{" "}
            {formatDateRange(rangeFrom || null, rangeTo || null)}
          </p>
          {priceTicker ? (
            <MembershipPriceChart
              ticker={priceTicker}
              summary={rangeQuery.data}
              window={{ from: rangeFrom, to: rangeTo }}
              onPickDate={onPickDate}
              onOpenTicker={onOpenTicker}
              markDate={markDate}
            />
          ) : showSectorComposition && rangeQuery.data.sector_counts ? (
            <SectorMembershipAreaChart
              dates={dates}
              memberCounts={memberCounts}
              sectorCounts={rangeQuery.data.sector_counts}
              height={height}
              onHoverDate={onHoverDate}
              onClickDate={(d) => onPickDate?.(d)}
              markDate={markDate}
              memberLabel={memberLabel}
              afterRules={afterRules}
            />
          ) : (
            <ProbeRangeChart
              dates={dates}
              memberCounts={memberCounts}
              membersOnly
              height={height}
              onHoverDate={onHoverDate}
              onClickDate={(d) => onPickDate?.(d)}
            />
          )}
        </>
      )}
      {/* silence the unused-key warning without changing the query identity */}
      <span className="hidden" data-spec-key={liveSpecKey.slice(0, 0)} />
    </div>
  );
}
