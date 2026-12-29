import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Area, AreaChart, CartesianGrid, ChartTooltip, Line, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { fetchPaperDeployment, type PaperDeployment } from "../api/paperDeployments";
import {
  alertCountWords,
  holdingGain,
  returnsSinceStart,
  stopDistance,
  type AccountPoint,
  type Holding,
  type MarketRuleResult,
  type PendingOrder,
} from "../dashboard/deploymentBook";
import { DeploymentStrip } from "../dashboard/DeploymentStrip";
import { EXAMPLE_BOOK } from "../dashboard/exampleDeployment";
import { startDate, useDeployments, useRulesRead, type RulesRead } from "../dashboard/useDeployments";
import { axisSpanDays, formatAxisDate, formatDate, formatMoney, formatNumber, formatPercent } from "../lib/format";
import { NONE_APPROVED, NONE_APPROVED_LEAD, READINESS_CHECKING, usePaperReadiness } from "../lib/paperReadiness";
import { crossingWords, measureById, measureReading, MEASURES, type MarketDay } from "../market/measures";
import { useMarketDays } from "../market/useMarketData";
import type { StudioMode } from "../types";
import { DataTable, type GridColumn } from "./DataTable";
import { PanelState, panelStatus } from "./PanelState";
import { DeploymentMonitor, DeploymentRow } from "./PromotePanel";
import { DateNavigator } from "./workbench/DateNavigator";

export const EXAMPLE_LABEL = "Example figures";
export const EXAMPLE_LEAD = "No deployment exists yet, so the parts below show invented figures, each labelled as an example.";
export const ACCOUNT_NOT_SERVED = "This deployment's account value over time is not available yet.";
export const HOLDINGS_NOT_SERVED = "This deployment's holdings, their gain and their stops are not available yet.";
export const ORDERS_NOT_SERVED = "The next session's orders are not available yet.";
export const RULE_RESULTS_NOT_SERVED = "Whether each rule holds is not available yet.";

const UNKNOWN = "unknown";
const sessionDate = (value: string | null | undefined) => (value && /^\d{4}-\d{2}-\d{2}/.test(value) ? formatDate(value.slice(0, 10)) : UNKNOWN);

/** One part of the page. An example part carries its label, so nobody reads it as their own figures. */
function Part({ title, description, example = false, testId, children }: { title: string; description?: string; example?: boolean; testId: string; children: ReactNode }) {
  return (
    <Card data-testid={testId} className="overflow-hidden p-0 shadow-none">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b px-3 py-2.5 sm:px-4">
        <div>
          <h3 className="text-sm font-semibold">{title}</h3>
          {description ? <p className="mt-0.5 text-xs text-muted-foreground">{description}</p> : null}
        </div>
        {example ? (
          <span data-testid="example-label" className="rounded border border-warn px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-warn">
            {EXAMPLE_LABEL}
          </span>
        ) : null}
      </div>
      {children}
    </Card>
  );
}

const NotServed = ({ children }: { children: ReactNode }) => <p className="px-3 py-4 text-[12px] text-ink-muted sm:px-4">{children}</p>;

function AccountChart({ points }: { points: AccountPoint[] }) {
  const data = returnsSinceStart(points);
  const span = axisSpanDays(data[0]?.date, data[data.length - 1]?.date);
  const percent = (value: unknown) => (typeof value === "number" ? formatPercent(value, { digits: 1, sign: "always" }) : UNKNOWN);
  return (
    <div className="h-56 min-w-0 p-3 sm:h-72 sm:p-4">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
          <CartesianGrid vertical={false} {...gridDefaults} />
          <XAxis dataKey="date" tickFormatter={(value: string) => formatAxisDate(value, span)} minTickGap={28} {...axisDefaults} />
          <YAxis domain={["auto", "auto"]} width={52} tickFormatter={(value: number) => formatPercent(value, { digits: 0 })} {...axisDefaults} />
          <ChartTooltip title="Return since the start" labelFormatter={(value) => formatDate(String(value))} formatter={(value, name) => `${percent(value)} · ${name}`} />
          <Area type="monotone" dataKey="account" name="Account value" stroke="#2563eb" fill="#2563eb" fillOpacity={0.1} strokeWidth={2} dot={false} isAnimationActive={false} />
          <Line type="monotone" dataKey="spy" name="SPY" stroke="#64748b" strokeWidth={2} dot={false} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

const percentOrUnknown = (value: number | null) => (value === null ? UNKNOWN : formatPercent(value, { digits: 1, sign: "always" }));
const priceOrUnknown = (value: number | null) => (value === null ? UNKNOWN : formatMoney(value, { digits: 2 }));

/** How far a holding's last price is from its stop, in words that can't be read backwards. */
export function stopWords(holding: Holding): string {
  if (holding.stop_price === null) return "No stop";
  const distance = stopDistance(holding);
  if (distance === null) return UNKNOWN;
  const size = formatPercent(Math.abs(distance), { digits: 1 });
  return distance >= 0 ? `${size} above its stop` : `${size} below its stop`;
}

const HOLDING_COLUMNS: GridColumn<Holding>[] = [
  { id: "symbol", label: "Symbol", accessor: (row) => row.symbol, always: true },
  { id: "quantity", label: "Shares", accessor: (row) => row.quantity, align: "right", cell: (row) => formatNumber(row.quantity, { digits: 0 }) },
  { id: "entry", label: "Entry price", accessor: (row) => row.entry_price, align: "right", cell: (row) => priceOrUnknown(row.entry_price) },
  { id: "last", label: "Last close", accessor: (row) => row.last_price, align: "right", cell: (row) => priceOrUnknown(row.last_price) },
  { id: "gain", label: "Gain", accessor: (row) => holdingGain(row), align: "right", cell: (row) => percentOrUnknown(holdingGain(row)) },
  { id: "stop", label: "Stop", accessor: (row) => row.stop_price, align: "right", cell: (row) => (row.stop_price === null ? "No stop" : priceOrUnknown(row.stop_price)) },
  { id: "distance", label: "Distance to stop", accessor: (row) => stopDistance(row), align: "right", cell: (row) => stopWords(row) },
  { id: "exit", label: "Exit due", accessor: (row) => row.exit_due, cell: (row) => row.exit_due ?? "None" },
];

const ORDER_COLUMNS: GridColumn<PendingOrder>[] = [
  { id: "symbol", label: "Symbol", accessor: (row) => row.symbol, always: true },
  { id: "order", label: "Order", accessor: (row) => row.side, cell: (row) => `${row.side === "buy" ? "Buy" : "Sell"} ${formatNumber(row.quantity, { digits: 0 })} shares` },
  { id: "type", label: "Type", accessor: (row) => row.order_type },
  { id: "reason", label: "Why", accessor: (row) => row.reason },
];

const TABLE = { showColumnToggle: false, showDensityToggle: false, persistColumns: false, enableSorting: false } as const;

function ruleHoldsWords(holds: boolean | null): string {
  if (holds === null) return "Not evaluated";
  return holds ? "Holds" : "Does not hold";
}

function ExampleRules({ rules, onOpenMarket }: { rules: MarketRuleResult[]; onOpenMarket: (measureId: string) => void }) {
  return (
    <ul>
      {rules.map((rule) => {
        const measure = measureById(rule.measure);
        return (
          <li key={rule.measure} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-3 py-2 last:border-b-0 sm:px-4">
            <span className="min-w-0 text-[12px] text-ink">{rule.rule}</span>
            <span className="flex items-center gap-3">
              <span className="text-[12px] font-medium text-ink">{ruleHoldsWords(rule.holds)}</span>
              {measure ? (
                <Button type="button" size="sm" variant="outline" onClick={() => onOpenMarket(measure.id)}>
                  Open on Market
                </Button>
              ) : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/** The measures the deployment's rules read, each with its stored reading. No rule is evaluated here. */
function RulesReadList({ rules, days, asOf, onOpenMarket }: { rules: RulesRead; days: MarketDay[]; asOf: string; onOpenMarket: (measureId: string) => void }) {
  if (rules.kind === "loading" || rules.kind === "none") return <NotServed>Checking which measures its rules read…</NotServed>;
  if (rules.kind === "unknown") return <NotServed>{rules.reason}</NotServed>;
  const read = MEASURES.filter((measure) => rules.measures.has(measure.id));
  return (
    <>
      {read.length === 0 ? (
        <NotServed>
          {rules.others > 0
            ? `Its rules read ${rules.others} stored market ${rules.others === 1 ? "figure" : "figures"} that Market doesn't chart yet.`
            : "Its rules read no market measure."}
        </NotServed>
      ) : (
        <ul data-testid="rules-read">
          {read.map((measure) => (
            <li key={measure.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-3 py-2 sm:px-4">
              <span className="min-w-0">
                <span className="block text-[12px] font-medium text-ink">{measure.name}</span>
                <span className="block text-[11px] text-ink-muted">{days.length === 0 ? "Checking the stored figure…" : crossingWords(measure, measureReading(measure, days, asOf))}</span>
              </span>
              <Button type="button" size="sm" variant="outline" onClick={() => onOpenMarket(measure.id)}>
                Open on Market
              </Button>
            </li>
          ))}
        </ul>
      )}
      {read.length > 0 ? <p className="px-3 py-2 text-[11px] text-ink-muted sm:px-4">{RULE_RESULTS_NOT_SERVED}</p> : null}
    </>
  );
}

/** A row's last and next session and its alerts, from the single deployment's own record. */
function SessionFacts({ deployment }: { deployment: PaperDeployment }) {
  const query = useQuery({
    queryKey: ["paper-deployment", deployment.deployment_id],
    queryFn: () => fetchPaperDeployment(deployment.deployment_id),
    staleTime: 10_000,
  });
  const detail = query.data;
  const text = !detail
    ? query.error
      ? "Its sessions and alerts couldn't be loaded."
      : "Checking its sessions and alerts…"
    : [
        `Last session ${sessionDate(detail.sessions?.[0]?.session)}`,
        detail.holds_slot ? `Next session ${sessionDate(detail.next_session)}` : null,
        alertCountWords(detail.alerts?.length),
      ]
        .filter(Boolean)
        .join(" · ");
  return (
    <p data-testid="deployment-facts" className="border-b px-3 pb-2 text-[10px] text-ink-muted">
      {text}
    </p>
  );
}

export function DashboardView({
  asOf,
  availableDates,
  onSelectDate,
  onModeChange,
  onOpenMarket,
}: {
  /** The session the page reads, shared with Market. */
  asOf: string;
  /** The stored sessions, newest first. */
  availableDates: string[];
  onSelectDate: (date: string) => void;
  onModeChange: (mode: StudioMode) => void;
  /** Opens Market, on a measure when one is named. */
  onOpenMarket: (measureId?: string) => void;
}) {
  // The same paper deployments, read the same way, as Deploy's monitor (#896): one status for both.
  const selection = useDeployments();
  const { query: deploymentsQuery, runsQuery, deployments, selected, selectedId, select, nameOf } = selection;
  const readiness = usePaperReadiness(runsQuery.data);
  const rules = useRulesRead(selected);
  const { days } = useMarketDays(asOf, startDate(selected));
  const detailQuery = useQuery({
    queryKey: ["paper-deployment", selectedId],
    queryFn: () => fetchPaperDeployment(selectedId!),
    enabled: Boolean(selectedId),
    staleTime: 10_000,
  });
  // The list's first-load state (#1000); a failed refetch keeps the rows on screen.
  const deploymentsStatus = panelStatus(deploymentsQuery, { what: "your paper deployments" });
  const none = deploymentsStatus.kind === "ready" && deployments.length === 0;
  const detail = detailQuery.data;
  const positions = detail?.open_positions;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-end justify-between gap-3 border-b bg-background px-3 py-3 sm:px-4">
        <PageHeadline header="Dashboard" subheader="Your paper deployments, and the one you select beside the market." className="space-y-1" />
        <div className="flex flex-wrap items-center gap-2">
          {asOf ? <DateNavigator currentDate={asOf} availableDates={availableDates} onChangeDate={onSelectDate} compact /> : null}
          <Button type="button" onClick={() => onModeChange("deploy")} variant="outline" size="sm">
            Open Deploy
          </Button>
        </div>
      </header>
      <DeploymentStrip selection={selection} days={days} asOf={asOf} onOpenMarket={() => onOpenMarket()} />

      {/* Paper deployments only (ADR 0100 rule 1); the older local launcher's list is gone (#932). */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 sm:p-4">
        <div className={deployments.length > 0 ? "grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,5fr)]" : ""}>
          <Part title="Paper deployments" description="What the paper runner last said about each one. Select one to see it." testId="dashboard-deployments-part">
            {deploymentsStatus.kind !== "ready" ? (
              <div className="p-3 sm:p-4">
                <PanelState size="inline" testId="dashboard-deployments-state" status={deploymentsStatus} />
              </div>
            ) : deployments.length === 0 ? (
              <div className="px-4 py-8 text-center">
                <p className="text-sm text-muted-foreground">Nothing deployed yet.</p>
                {readiness.kind === "closed" ? (
                  // The runs and what each still needs are on Deploy (#949 point 2).
                  <>
                    <p data-testid="paper-closed" className="mx-auto mt-2 max-w-md text-[12px] text-ink">
                      {readiness.text === NONE_APPROVED ? NONE_APPROVED_LEAD : readiness.text}
                    </p>
                    <Button type="button" onClick={() => onModeChange("deploy")} className="mt-3" variant="outline" size="sm">
                      Choose a run on Deploy
                    </Button>
                  </>
                ) : readiness.kind === "unknown" ? (
                  <p data-testid="paper-closed" className="mx-auto mt-2 max-w-md text-[12px] text-ink">{readiness.text}</p>
                ) : readiness.kind === "checking" ? (
                  <p data-testid="paper-checking" className="mx-auto mt-2 max-w-md text-[12px] text-ink-muted">{READINESS_CHECKING}</p>
                ) : (
                  <Button type="button" onClick={() => onModeChange("deploy")} className="mt-3" size="sm">
                    Go to Deploy
                  </Button>
                )}
              </div>
            ) : (
              <ul data-testid="dashboard-deployments">
                {deployments.map((d) => (
                  <li key={d.deployment_id} className={d.deployment_id === selectedId ? "bg-surface-sunk" : ""}>
                    <DeploymentRow deployment={d} name={nameOf(d)} selected={d.deployment_id === selectedId} onSelect={() => select(d.deployment_id)} />
                    <SessionFacts deployment={d} />
                  </li>
                ))}
              </ul>
            )}
          </Part>

          {deployments.length > 0 ? (
            <div className="min-w-0 space-y-4">
              {selected && selectedId ? (
                <>
                  <Card data-testid="dashboard-selected" className="p-3 shadow-none sm:p-4">
                    <DeploymentMonitor deploymentId={selectedId} summary={selected} name={nameOf(selected)} />
                  </Card>
                  <Part title="Account value against SPY" description="Each as its return since the deployment's first session." testId="dashboard-account">
                    <NotServed>{ACCOUNT_NOT_SERVED}</NotServed>
                  </Part>
                  <Part title="Holdings" testId="dashboard-holdings">
                    <NotServed>
                      {typeof positions === "number" ? `The engine reports ${positions} open ${positions === 1 ? "position" : "positions"}. ` : ""}
                      {HOLDINGS_NOT_SERVED}
                    </NotServed>
                  </Part>
                  <Part title="The next session's orders" testId="dashboard-orders">
                    <NotServed>
                      {detail?.next_session ? `The next session is ${sessionDate(detail.next_session)}. ` : ""}
                      {ORDERS_NOT_SERVED}
                    </NotServed>
                  </Part>
                  <Part title="Market measures its rules read" testId="dashboard-rules">
                    <RulesReadList rules={rules} days={days} asOf={asOf} onOpenMarket={onOpenMarket} />
                  </Part>
                </>
              ) : (
                <Card className="p-3 shadow-none sm:p-4">
                  <p className="text-[12px] text-ink-muted">Select a deployment.</p>
                </Card>
              )}
            </div>
          ) : null}
        </div>

        {none ? (
          // Example figures only while no deployment exists: once one does, its parts above say what is not available.
          <>
            <p data-testid="example-lead" className="text-[12px] text-ink">{EXAMPLE_LEAD}</p>
            <Part
              example
              title="Account value against SPY"
              description={`Each as its return since the deployment's first session, ${formatDate(EXAMPLE_BOOK.first_session)}.`}
              testId="example-account"
            >
              <AccountChart points={EXAMPLE_BOOK.account} />
            </Part>
            <Part example title="Holdings" description="Gain is since entry. Distance to stop is measured from the last close." testId="example-holdings">
              <DataTable rows={EXAMPLE_BOOK.holdings} columns={HOLDING_COLUMNS} viewId="dashboard-example-holdings" getRowId={(row) => row.symbol} {...TABLE} />
            </Part>
            <Part example title="The next session's orders" description={`For the session of ${formatDate(EXAMPLE_BOOK.next_session)}.`} testId="example-orders">
              <DataTable rows={EXAMPLE_BOOK.orders} columns={ORDER_COLUMNS} viewId="dashboard-example-orders" getRowId={(row) => `${row.side}-${row.symbol}`} {...TABLE} />
            </Part>
            <Part example title="Market rules it reads" description="Each rule opens its measure on Market." testId="example-rules">
              <ExampleRules rules={EXAMPLE_BOOK.market_rules} onOpenMarket={onOpenMarket} />
            </Part>
          </>
        ) : null}
      </div>
    </div>
  );
}
