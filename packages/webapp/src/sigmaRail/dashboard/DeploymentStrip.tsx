import type { ReactNode } from "react";
import { formatDate, formatMoney, formatPercent } from "../lib/format";
import { measureReading, MEASURES, sessionIndex, sessionReturn, type MarketDay } from "../market/measures";
import { RunnerBadge } from "../components/PromotePanel";
import { startDate, type DeploymentSelection } from "./useDeployments";

export const NO_DEPLOYMENT = "No deployment is running.";
export const RETURN_NOT_SERVED = "Its return is not available yet.";

function Half({ label, onOpen, opens, testId, children }: { label: string; onOpen?: () => void; opens: string; testId: string; children: ReactNode }) {
  const body = (
    <>
      <span className="text-[10px] font-medium uppercase tracking-wide text-ink-faint">{label}</span>
      <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 text-[12px] text-ink">{children}</span>
    </>
  );
  const shape = "flex min-w-0 flex-1 flex-col items-start gap-0.5 px-3 py-2 text-left sm:px-4";
  // The half for the page the person is on opens nothing, so it is not a button.
  if (!onOpen) return <div data-testid={testId} className={shape}>{body}</div>;
  return (
    <button type="button" onClick={onOpen} aria-label={opens} data-testid={testId} className={`${shape} hover:bg-surface-sunk`}>
      {body}
    </button>
  );
}

/**
 * The strip the Dashboard and Market pages share (issue 1654): the selected deployment beside
 * SPY over the same dates. Each half opens its page. The deployment's own return is not served
 * yet, so the strip says so and never shows a made-up figure.
 */
export function DeploymentStrip({
  selection,
  days,
  asOf,
  onOpenDashboard,
  onOpenMarket,
}: {
  selection: DeploymentSelection;
  /** The stored market figures by session, oldest first; empty while they load. */
  days: MarketDay[];
  asOf: string;
  /** Left out on the page the half would open. */
  onOpenDashboard?: () => void;
  onOpenMarket?: () => void;
}) {
  const { selected, deployments, query, nameOf } = selection;
  const started = startDate(selected);
  const spy = MEASURES[0];
  const at = sessionIndex(days, asOf);
  const reading = measureReading(spy, days, asOf);
  const since = selected && started ? sessionReturn(days, "spy_close", started, asOf) : null;
  const dayChange = at > 0 ? sessionReturn(days, "spy_close", days[at - 1].date, asOf) : null;

  return (
    <div data-testid="deployment-strip" className="flex shrink-0 flex-col divide-y border-b bg-background sm:flex-row sm:divide-x sm:divide-y-0">
      <Half label="Deployment" opens="Open Dashboard" onOpen={onOpenDashboard} testId="strip-deployment">
        {query.data === undefined ? (
          <span className="text-ink-muted">{query.error ? "Studio couldn't load your paper deployments." : "Checking your paper deployments…"}</span>
        ) : selected ? (
          <>
            <span className="truncate font-medium">{nameOf(selected) ?? "Strategy not recorded"}</span>
            <span className="text-[10px]">
              <RunnerBadge deployment={selected} />
            </span>
            <span className="text-ink-muted">
              {started ? `Started ${formatDate(started)}. ` : "Its start date is not on record. "}
              {RETURN_NOT_SERVED}
            </span>
          </>
        ) : deployments.length === 0 ? (
          <span>{NO_DEPLOYMENT}</span>
        ) : (
          <span>Choose one of your {deployments.length} deployments on Dashboard.</span>
        )}
      </Half>
      <Half label={since ? "SPY over the same dates" : "SPY"} opens="Open Market" onOpen={onOpenMarket} testId="strip-spy">
        {days.length === 0 ? (
          <span className="text-ink-muted">Checking SPY's stored closes…</span>
        ) : since ? (
          since.value === null ? (
            <span>SPY's return since {formatDate(started)} is unknown: a close is not stored.</span>
          ) : (
            <span>
              <span className="font-medium">{formatPercent(since.value, { sign: "always" })}</span> from {formatDate(since.from)} to {formatDate(since.to)}.
            </span>
          )
        ) : reading.value === null ? (
          <span>SPY's close is not stored for this session.</span>
        ) : (
          <span>
            Closed at <span className="font-medium">{formatMoney(reading.value, { digits: 2 })}</span> on {formatDate(reading.date)}
            {dayChange && dayChange.value !== null ? `, ${formatPercent(dayChange.value, { sign: "always" })} from the session before.` : "."}
          </span>
        )}
      </Half>
    </div>
  );
}
