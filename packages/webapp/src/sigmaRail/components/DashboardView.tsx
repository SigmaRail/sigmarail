import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { useNavigationType, useSearchParams } from "react-router-dom";
import { About } from "./About";
import { useQueries, useQuery } from "@tanstack/react-query";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Area, AreaChart, CartesianGrid, ChartTooltip, Line, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { alertWords, fetchPaperDeployment, type PaperDeployment } from "../api/paperDeployments";
import { holdingFacts, totalOf, type Account, type HoldingFacts } from "../dashboard/accountBook";
import { holdingGain, returnsSinceStart, stopDistance, type AccountPoint, type Holding, type MarketRuleResult, type PendingOrder } from "../dashboard/deploymentBook";
import { EXAMPLE_ACCOUNTS, EXAMPLE_PAPER, exampleAccountOf, exampleAlertWords, exampleDetail, type ExampleDeployment } from "../dashboard/exampleDeployment";
import { alertsNeedingWords, performanceOf, type Performance, type ValuePoint } from "../dashboard/performance";
import { useDeployments, useRulesRead, type RulesRead } from "../dashboard/useDeployments";
import { axisSpanDays, formatAxisDate, formatDate, formatMoney, formatPercent } from "../lib/format";
import { NONE_APPROVED, NONE_APPROVED_LEAD, READINESS_CHECKING, usePaperReadiness } from "../lib/paperReadiness";
import { isPrivate, ownMoney, ownShares, setPrivate, usePrivate } from "../lib/privacy";
import { MEASURES } from "../market/measures";
import { Sparkline } from "../market/Sparkline";
import type { StudioMode } from "../types";
import { DataTable, type GridColumn } from "./DataTable";
import { PanelState, panelStatus } from "./PanelState";
import { DeploymentMonitor, DeploymentRow } from "./PromotePanel";
import { V3TickerQuickLook } from "./strategyV3/V3TickerQuickLook";
import { TickerLink } from "./TickerLink";

export const EXAMPLE_LABEL = "Example figures";
export const ACCOUNTS_EXAMPLE_LEAD = "Account figures are not available yet, so the accounts, holdings and totals here are examples.";
export const PAPER_EXAMPLE_LEAD = "No paper deployment exists yet, so the rows below are examples.";
export const NOT_YET = "Not available yet";
export const ACCOUNT_NOT_SERVED = "This deployment's account value over time is not available yet.";
export const HOLDINGS_NOT_SERVED = "This deployment's holdings, their gain and their stops are not available yet.";
export const ORDERS_NOT_SERVED = "The next session's orders are not available yet.";
export const RULE_RESULTS_NOT_SERVED = "Whether each rule holds is not available yet.";

const UNKNOWN = "unknown";
/** A fact the account does not give, in a table cell. */
const UNKNOWN_CELL = "Unknown";
const sessionDate = (value: string | null | undefined) => (value && /^\d{4}-\d{2}-\d{2}/.test(value) ? formatDate(value.slice(0, 10)) : UNKNOWN);

/** One part of the page. An example part carries its label, so nobody reads it as their own figures. */
type Heading = RefObject<HTMLHeadingElement | null>;

function Part({ title, description, example = false, quiet = false, testId, heading, children }: { title: string; description?: ReactNode; example?: boolean; quiet?: boolean; testId: string; heading?: Heading; children: ReactNode }) {
  return (
    <Card data-testid={testId} className={`overflow-hidden p-0 shadow-none ${quiet ? "opacity-70" : ""}`}>
      <div className="flex flex-wrap items-center gap-x-1.5 border-b px-3 py-1">
        <h3 ref={heading} tabIndex={heading ? -1 : undefined} data-testid={heading ? "opened-heading" : undefined} className="text-[13px] font-semibold outline-none">
          {title}
        </h3>
        {description ? <About what={title}>{description}</About> : null}
        {example ? (
          <span data-testid="example-label" className="ml-auto shrink-0 rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-amber-900">
            {EXAMPLE_LABEL}
          </span>
        ) : null}
      </div>
      {children}
    </Card>
  );
}

/** A part with one sentence and nothing else to show: a line, not a card. */
const PartLine = ({ title, testId, children }: { title: string; testId: string; children: ReactNode }) => (
  <div data-testid={testId} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-1 text-[12px]">
    <h3 className="font-semibold text-ink">{title}</h3>
    {children}
  </div>
);
const Said = ({ children }: { children: ReactNode }) => <span className="text-ink-muted">{children}</span>;

const NotServed = ({ children }: { children: ReactNode }) => <p className="px-3 py-2 text-[12px] text-ink-muted">{children}</p>;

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
          <ChartTooltip title="Return since the first session" labelFormatter={(value) => formatDate(String(value))} formatter={(value) => percent(value)} />
          <Area type="monotone" dataKey="account" name="This deployment" stroke="#2563eb" fill="#2563eb" fillOpacity={0.1} strokeWidth={2} dot={false} isAnimationActive={false} />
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

/** With Private on there is no Shares column, in place of a column of hidden cells. */
const deploymentHoldingColumns = (): GridColumn<Holding>[] => ALL_HOLDING_COLUMNS.filter((column) => !(isPrivate() && column.id === "quantity"));

const ALL_HOLDING_COLUMNS: GridColumn<Holding>[] = [
  { id: "symbol", label: "Symbol", accessor: (row) => row.symbol, always: true },
  { id: "quantity", label: "Shares", accessor: (row) => row.quantity, align: "right", cell: (row) => ownShares(row.quantity, { digits: 0 }) },
  { id: "entry", label: "Entry price", accessor: (row) => row.entry_price, align: "right", cell: (row) => priceOrUnknown(row.entry_price) },
  { id: "last", label: "Last close", accessor: (row) => row.last_price, align: "right", cell: (row) => priceOrUnknown(row.last_price) },
  { id: "gain", label: "Gain", accessor: (row) => holdingGain(row), align: "right", cell: (row) => percentOrUnknown(holdingGain(row)) },
  { id: "stop", label: "Stop", accessor: (row) => row.stop_price, align: "right", cell: (row) => (row.stop_price === null ? "No stop" : priceOrUnknown(row.stop_price)) },
  { id: "distance", label: "Distance to stop", accessor: (row) => stopDistance(row), align: "right", cell: (row) => stopWords(row) },
  { id: "exit", label: "Exit due", accessor: (row) => row.exit_due, cell: (row) => row.exit_due ?? "None" },
];

/** An order's side and size; with Private on, the size is left out of the page. */
const orderWords = (order: PendingOrder) => {
  const side = order.side === "buy" ? "Buy" : "Sell";
  return isPrivate() ? side : `${side} ${ownShares(order.quantity, { digits: 0 })} shares`;
};

const ORDER_COLUMNS: GridColumn<PendingOrder>[] = [
  { id: "symbol", label: "Symbol", accessor: (row) => row.symbol, always: true },
  { id: "order", label: "Order", accessor: (row) => row.side, cell: (row) => orderWords(row) },
  { id: "type", label: "Type", accessor: (row) => row.order_type },
  { id: "reason", label: "Why", accessor: (row) => row.reason },
];

const TABLE = { showColumnToggle: false, showDensityToggle: false, persistColumns: false, enableSorting: false } as const;


const PERCENT = { digits: 1, sign: "always" } as const;
/** A figure of a served series: a missing one reads Unknown, never 0. */
const percentCell = (value: number | null) => (value === null ? UNKNOWN_CELL : formatPercent(value, PERCENT));
const lastOf = (points: ValuePoint[]) => points[points.length - 1]?.value ?? null;
const shareOf = (part: number | null, whole: number | null) => (part !== null && whole !== null && whole > 0 ? part / whole : null);

/** One row of a performance table: an account, a part of one, or a paper deployment. */
type PerformanceRow = {
  id: string;
  name: ReactNode;
  state: string | null;
  /** Null while no service returns the row's value per session. */
  performance: Performance | null;
  /** What stands for the value while Private is on; undefined when no percentage does. */
  share?: number | null;
  alerts: ReactNode;
};

function performanceColumns(first: string, shares: boolean): GridColumn<PerformanceRow>[] {
  const figure = (read: (performance: Performance) => number | null) => (row: PerformanceRow) => (row.performance ? percentCell(read(row.performance)) : NOT_YET);
  const value = (row: PerformanceRow) => {
    if (!row.performance) return NOT_YET;
    if (isPrivate() && shares) return row.share == null ? UNKNOWN_CELL : formatPercent(row.share, { digits: 1 });
    return row.performance.value === null ? UNKNOWN_CELL : ownMoney(row.performance.value, { digits: 0 });
  };
  return [
    { id: "name", label: first, accessor: (row) => row.id, always: true, cell: (row) => row.name },
    { id: "state", label: "State", accessor: (row) => row.state, cell: (row) => row.state ?? "" },
    { id: "value", label: isPrivate() && shares ? "Share" : "Value", accessor: (row) => row.performance?.value, align: "right", cell: value },
    { id: "today", label: "Today", accessor: (row) => row.performance?.today, align: "right", cell: figure((p) => p.today) },
    { id: "since", label: "Return since start", accessor: (row) => row.performance?.since_start, align: "right", cell: figure((p) => p.since_start) },
    { id: "spy", label: "SPY, same dates", accessor: (row) => row.performance?.spy_since_start, align: "right", cell: figure((p) => p.spy_since_start) },
    { id: "drop", label: "Worst drop from a high", accessor: (row) => row.performance?.worst_drop, align: "right", cell: figure((p) => p.worst_drop) },
    { id: "line", label: "Return over time", accessor: () => null, cell: (row) => (row.performance ? <Sparkline values={row.performance.line} className="text-ink-muted" /> : null) },
    { id: "alerts", label: "Alerts", accessor: () => null, cell: (row) => row.alerts },
  ];
}

function PerformanceTable({ rows, first, viewId, shares = false, withState = true }: { rows: PerformanceRow[]; first: string; viewId: string; shares?: boolean; withState?: boolean }) {
  // The same columns from one render to the next, so the table keeps its cells and what is in them.
  const columns = useMemo(() => performanceColumns(first, shares).filter((column) => withState || column.id !== "state"), [first, shares, withState]);
  return <DataTable rows={rows} columns={columns} viewId={viewId} getRowId={(row) => row.id} {...TABLE} />;
}

/** A name that opens something. `openKey` lets the page put the focus back on it afterwards. At phone width it is 40 px tall to tap. */
const NameButton = ({ children, onClick, openKey, indent = false, strong = false }: { children: ReactNode; onClick: () => void; openKey: string; indent?: boolean; strong?: boolean }) => (
  <Button
    type="button"
    variant="link"
    size="sm"
    data-open-key={openKey}
    onClick={onClick}
    className={`h-auto min-h-10 p-0 text-left text-[12px] sm:min-h-0 ${indent ? "ml-4" : ""} ${strong ? "font-semibold" : "font-normal"}`}
  >
    {children}
  </Button>
);

const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

/** What the page shows instead of the list: one deployment, or one account's holdings. */
type Opened = { kind: "deployment"; id: string } | { kind: "account"; id: string; byHand: boolean };

const keyOf = (opened: Opened) => (opened.kind === "account" ? `account:${opened.id}${opened.byHand ? ":by-hand" : ""}` : `deployment:${opened.id}`);

/** The opened view is in the address, so Back and a reload keep it. It carries names of things only, never an amount. */
function openedIn(params: URLSearchParams): Opened | null {
  const account = params.get("account");
  if (account) return { kind: "account", id: account, byHand: params.get("held") === "by-hand" };
  const deployment = params.get("deployment");
  return deployment ? { kind: "deployment", id: deployment } : null;
}

function withOpened(params: URLSearchParams, opened: Opened | null): URLSearchParams {
  const next = new URLSearchParams(params);
  for (const key of ["account", "held", "deployment"]) next.delete(key);
  if (opened?.kind === "account") {
    next.set("account", opened.id);
    if (opened.byHand) next.set("held", "by-hand");
  } else if (opened) next.set("deployment", opened.id);
  return next;
}

const detailOptions = (deploymentId: string) => ({
  queryKey: ["paper-deployment", deploymentId],
  queryFn: () => fetchPaperDeployment(deploymentId),
  staleTime: 10_000,
});

/** The alerts that need a person, across the deployments, from each deployment's own record. */
function NeedsYou({ deployments, nameOf, onOpen }: { deployments: PaperDeployment[]; nameOf: (d: PaperDeployment) => string | undefined; onOpen: (deploymentId: string) => void }) {
  const records = useQueries({ queries: deployments.map((d) => detailOptions(d.deployment_id)) });
  const items = deployments.flatMap((d, i) =>
    (records[i]?.data?.alerts ?? [])
      .map((alert) => alertWords(alert))
      .filter((words) => words.act)
      .map((words, n) => ({ key: `${d.deployment_id}-${n}`, deploymentId: d.deployment_id, text: `${nameOf(d) ?? "Strategy not recorded"}: ${sentence(words.what)}` })),
  );
  const checking = records.some((record) => record.isPending);
  const failed = records.some((record) => record.isError);
  const incomplete = failed ? <Said>Alerts couldn't be loaded for every deployment, so this list may be incomplete. Reload the page to try again.</Said> : null;
  if (items.length === 0) {
    return (
      <PartLine title="Needs you" testId="dashboard-needs-you">
        {checking ? <Said>Checking your deployments' alerts…</Said> : failed ? null : <Said>No alert needs you.</Said>}
        {incomplete}
      </PartLine>
    );
  }
  return (
    <Part title="Needs you" testId="dashboard-needs-you">
      <ul>
        {items.map((item) => (
          <li key={item.key} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-3 py-1 last:border-b-0">
            <span className="min-w-0 text-[12px] text-ink">{item.text}</span>
            <Button type="button" size="sm" variant="outline" className="h-10 sm:h-7" onClick={() => onOpen(item.deploymentId)}>
              Open
            </Button>
          </li>
        ))}
      </ul>
      {incomplete ? <p className="border-t px-3 py-1 text-[12px]">{incomplete}</p> : null}
    </Part>
  );
}

/** A row's last and next session and the alerts that need a person, from the deployment's own record. */
function RowFacts({ deployment }: { deployment: PaperDeployment }) {
  const query = useQuery(detailOptions(deployment.deployment_id));
  const detail = query.data;
  const needing = (detail?.alerts ?? []).filter((alert) => alertWords(alert).act).length;
  const text = !detail
    ? query.error
      ? "Its sessions and alerts couldn't be loaded."
      : "Checking its sessions and alerts…"
    : [
        `Last session ${sessionDate(detail.sessions?.[0]?.session)}`,
        detail.holds_slot ? `Next session ${sessionDate(detail.next_session)}` : null,
        alertsNeedingWords(needing),
      ]
        .filter(Boolean)
        .join(" · ");
  return (
    <p data-testid="deployment-facts" className="px-3 pb-2 text-[10px] text-ink-muted">
      {text}
    </p>
  );
}

function realRows(deployments: PaperDeployment[], nameOf: (d: PaperDeployment) => string | undefined, onOpen: (id: string) => void): PerformanceRow[] {
  return deployments.map((d) => ({
    id: d.deployment_id,
    name: (
      <div className="min-w-56 sm:flex sm:flex-wrap sm:items-center sm:gap-x-3" data-open-key={keyOf({ kind: "deployment", id: d.deployment_id })}>
        <DeploymentRow deployment={d} name={nameOf(d)} selected={false} onSelect={() => onOpen(d.deployment_id)} />
        <RowFacts deployment={d} />
      </div>
    ),
    state: null,
    performance: null,
    alerts: null,
  }));
}

function exampleRows(deployments: ExampleDeployment[], onOpen: (id: string) => void): PerformanceRow[] {
  return deployments.map((d) => ({
    id: d.deployment_id,
    name: (
      <NameButton openKey={keyOf({ kind: "deployment", id: d.deployment_id })} onClick={() => onOpen(d.deployment_id)}>
        {d.strategy}
      </NameButton>
    ),
    state: d.state,
    performance: performanceOf(d.sessions),
    alerts: exampleAlertWords(d.alerts_needing_person),
  }));
}

/** Each account, then its parts under it. A part's value is a share of its account's, never added to it. */
function accountRows(accounts: Account[], onOpen: (opened: Opened) => void): PerformanceRow[] {
  const total = lastOf(totalOf(accounts));
  return accounts.flatMap((account) => {
    const value = lastOf(account.sessions);
    const whole: Opened = { kind: "account", id: account.account_id, byHand: false };
    return [
      {
        id: account.account_id,
        name: (
          <NameButton strong openKey={keyOf(whole)} onClick={() => onOpen(whole)}>
            {account.name}
          </NameButton>
        ),
        state: null,
        performance: performanceOf(account.sessions),
        share: shareOf(value, total),
        alerts: null,
      },
      ...account.parts.map((part): PerformanceRow => {
        const target: Opened = part.kind === "by_hand" ? { kind: "account", id: account.account_id, byHand: true } : { kind: "deployment", id: part.deployment_id! };
        return {
          id: `${account.account_id}-${part.deployment_id ?? "by-hand"}`,
          name: (
            <NameButton indent openKey={keyOf(target)} onClick={() => onOpen(target)}>
              {part.kind === "by_hand" ? "Held by hand" : part.strategy ?? "Strategy not recorded"}
            </NameButton>
          ),
          state: part.state,
          performance: performanceOf(part.sessions),
          share: shareOf(lastOf(part.sessions), value),
          // The accounts are an example, so their alerts are too.
          alerts: part.kind === "by_hand" || part.alerts_needing_person === null ? null : exampleAlertWords(part.alerts_needing_person),
        };
      }),
    ];
  });
}

const Figure = ({ label, value }: { label: string; value: ReactNode }) => (
  <div className="min-w-0">
    <dt className="text-[11px] text-ink-muted">{label}</dt>
    <dd className="text-[15px] font-semibold tabular-nums text-ink">{value}</dd>
  </div>
);

/** The accounts together. Returns have deposits and withdrawals taken out. */
function Total({ accounts }: { accounts: Account[] }) {
  const points = totalOf(accounts);
  const performance = performanceOf(points);
  const last = points[points.length - 1];
  const before = points[points.length - 2];
  const change = last && before ? last.value - before.value - last.net_deposits : null;
  const todayNote = change === null || isPrivate() ? undefined : `${ownMoney(change, { digits: 0, sign: "always" })}, not counting deposits and withdrawals.`;
  return (
    <Part
      example
      title="All accounts"
      description={
        <>
          Paper deployments are not part of this total.
          {todayNote ? ` Today: ${todayNote}` : ""} SPY returned {percentCell(performance.spy_since_start)} over the same dates. Returns leave out deposits and
          withdrawals.
        </>
      }
      testId="example-total"
    >
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 px-3 py-1.5 sm:flex sm:flex-wrap sm:gap-x-10">
        <Figure label="Total value" value={performance.value === null ? UNKNOWN_CELL : ownMoney(performance.value, { digits: 0 })} />
        <Figure label="Today" value={percentCell(performance.today)} />
        <Figure label={points[0] ? `Return since ${formatDate(points[0].date)}` : "Return"} value={percentCell(performance.since_start)} />
        <Figure label="SPY, same dates" value={percentCell(performance.spy_since_start)} />
      </dl>
    </Part>
  );
}

function holdingColumns(asOf: string, onOpen: (ticker: string) => void, onOpenDeployment: (deploymentId: string) => void): GridColumn<HoldingFacts>[] {
  const columns: GridColumn<HoldingFacts>[] = [
    {
      id: "symbol",
      label: "Symbol",
      accessor: (row) => row.symbol,
      always: true,
      cell: (row) => <TickerLink ticker={row.symbol} asOf={asOf} onOpen={onOpen} className="inline-flex min-h-10 items-center sm:min-h-0" />,
    },
    {
      id: "held",
      label: "Held by",
      accessor: (row) => row.held_by,
      cell: (row) =>
        row.deployment_id === null ? (
          "By hand"
        ) : (
          <NameButton openKey={keyOf({ kind: "deployment", id: row.deployment_id })} onClick={() => onOpenDeployment(row.deployment_id!)}>
            {row.held_by ?? "Strategy not recorded"}
          </NameButton>
        ),
    },
    { id: "value", label: "Value", accessor: (row) => row.value, align: "right", cell: (row) => ownMoney(row.value, { digits: 0 }) },
    { id: "share", label: "Share of the account", accessor: (row) => row.share, align: "right", cell: (row) => (row.share === null ? UNKNOWN_CELL : formatPercent(row.share, { digits: 1 })) },
    { id: "today", label: "Today", accessor: (row) => row.today, align: "right", cell: (row) => percentCell(row.today) },
    { id: "gain", label: "Gain since bought", accessor: (row) => row.gain, align: "right", cell: (row) => percentCell(row.gain) },
    { id: "spy", label: "SPY since the same date", accessor: (row) => row.spy, align: "right", cell: (row) => percentCell(row.spy) },
  ];
  // With Private on the amount is not in the page at all; the share of the account stands for it.
  return isPrivate() ? columns.filter((column) => column.id !== "value") : columns;
}

/** Every holding of one account, with or without a deployment on it; or only those held by hand. */
function AccountHoldings({ account, byHand, asOf, heading, onOpenDeployment }: { account: Account; byHand: boolean; asOf: string; heading: Heading; onOpenDeployment: (deploymentId: string) => void }) {
  const [look, setLook] = useState<string | null>(null);
  const rows = holdingFacts(account, byHand);
  const open = useRef(onOpenDeployment);
  open.current = onOpenDeployment;
  const columns = useMemo(() => holdingColumns(asOf, setLook, (id) => open.current(id)), [asOf]);
  const value = lastOf(account.sessions);
  const cashShare = shareOf(account.cash, value);
  const cash =
    account.cash === null || (isPrivate() && cashShare === null)
      ? "Cash is unknown."
      : isPrivate()
        ? `Cash is ${formatPercent(cashShare!, { digits: 1 })} of the account.`
        : `Cash is ${ownMoney(account.cash, { digits: 0 })}${cashShare === null ? "" : `, ${formatPercent(cashShare, { digits: 1 })} of the account`}.`;
  return (
    <>
      <p data-testid="accounts-example-lead" className="px-1 text-[11px] text-ink">{ACCOUNTS_EXAMPLE_LEAD}</p>
      <Part
        example
        heading={heading}
        title={byHand ? `${account.name}: held by hand` : account.name}
        description={byHand ? "Holdings that no deployment bought." : "Every holding, whether a deployment bought it or you did."}
        testId="example-account-holdings"
      >
        <DataTable rows={rows} columns={columns} viewId="dashboard-account-holdings" getRowId={(row) => `${row.symbol}-${row.deployment_id ?? "by-hand"}`} {...TABLE} />
        {byHand ? null : <p className="border-t px-3 py-1 text-[12px] text-ink-muted">{cash}</p>}
      </Part>
      {look ? (
        <V3TickerQuickLook ticker={look} asOf={asOf} tickers={[...new Set(rows.map((row) => row.symbol))]} row={null} fields={[]} onStep={setLook} onClose={() => setLook(null)} />
      ) : null}
    </>
  );
}

/** An opened deployment names itself, and its account as the way to it; a paper deployment has no account. */
function DeploymentHeading({ strategy, state, account, onOpenAccount, heading }: { strategy: string; state: string; account?: Account | null; onOpenAccount?: (accountId: string) => void; heading: Heading }) {
  return (
    <div data-testid="deployment-heading">
      <h2 ref={heading} tabIndex={-1} data-testid="opened-heading" className="text-base font-semibold text-ink outline-none">
        {strategy}
      </h2>
      {account && onOpenAccount ? (
        <NameButton openKey={`from:${account.account_id}`} onClick={() => onOpenAccount(account.account_id)}>
          {state} in {account.name}
        </NameButton>
      ) : (
        <p className="text-[12px] text-ink-muted">{state} on paper</p>
      )}
    </div>
  );
}

function ruleHoldsWords(holds: boolean | null): string {
  if (holds === null) return "Not evaluated";
  return holds ? "Holds" : "Does not hold";
}

function ExampleRules({ rules }: { rules: MarketRuleResult[] }) {
  return (
    <ul>
      {rules.map((rule) => (
        <li key={rule.measure} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-3 py-2 last:border-b-0 sm:px-4">
          <span className="min-w-0 text-[12px] text-ink">{rule.rule}</span>
          <span className="text-[12px] font-medium text-ink">{ruleHoldsWords(rule.holds)}</span>
        </li>
      ))}
    </ul>
  );
}

/** The measures the deployment's rules read, by name. No rule is evaluated here. */
function RulesReadList({ rules }: { rules: RulesRead }) {
  if (rules.kind === "loading" || rules.kind === "none") return <NotServed>Checking which measures its rules read…</NotServed>;
  if (rules.kind === "unknown") return <NotServed>{rules.reason}</NotServed>;
  const read = MEASURES.filter((measure) => rules.measures.has(measure.id));
  if (read.length === 0) {
    return (
      <NotServed>
        {rules.others > 0 ? `Its rules read ${rules.others} stored market ${rules.others === 1 ? "figure" : "figures"} that Studio doesn't chart yet.` : "Its rules read no market measure."}
      </NotServed>
    );
  }
  return (
    <>
      <ul data-testid="rules-read">
        {read.map((measure) => (
          <li key={measure.id} className="border-b px-3 py-2 text-[12px] font-medium text-ink sm:px-4">
            {measure.name}
          </li>
        ))}
      </ul>
      <p className="px-3 py-2 text-[11px] text-ink-muted sm:px-4">{RULE_RESULTS_NOT_SERVED}</p>
    </>
  );
}

/** One real deployment: what the runner says, its start, stop, alerts and sessions, and what is not served yet. */
function RealDetail({ deployment, name, heading }: { deployment: PaperDeployment; name: string | undefined; heading: Heading }) {
  const rules = useRulesRead(deployment);
  const detail = useQuery(detailOptions(deployment.deployment_id)).data;
  const positions = detail?.open_positions;
  return (
    <>
      <DeploymentHeading heading={heading} strategy={name ?? "Strategy not recorded"} state={deployment.holds_slot ? "Running" : "Stopped"} />
      <Card data-testid="dashboard-selected" className="p-3 shadow-none">
        <DeploymentMonitor deploymentId={deployment.deployment_id} summary={deployment} name={name} />
      </Card>
      <PartLine title="Return against SPY" testId="dashboard-account">
        <Said>{ACCOUNT_NOT_SERVED}</Said>
      </PartLine>
      <PartLine title="Holdings" testId="dashboard-holdings">
        <Said>
          {typeof positions === "number" ? `It holds ${positions} ${positions === 1 ? "position" : "positions"}. ` : ""}
          {HOLDINGS_NOT_SERVED}
        </Said>
      </PartLine>
      <PartLine title={detail?.next_session ? `Orders for ${sessionDate(detail.next_session)}` : "Orders for the next session"} testId="dashboard-orders">
        <Said>{ORDERS_NOT_SERVED}</Said>
      </PartLine>
      <Part title="Its market rules" testId="dashboard-rules">
        <RulesReadList rules={rules} />
      </Part>
    </>
  );
}

function ExampleDetail({ deploymentId, heading, onOpenAccount }: { deploymentId: string; heading: Heading; onOpenAccount: (accountId: string) => void }) {
  const found = exampleDetail(deploymentId);
  const columns = useMemo(deploymentHoldingColumns, []);
  if (!found) return null;
  const { deployment, book } = found;
  return (
    <>
      <DeploymentHeading heading={heading} strategy={deployment.strategy} state={deployment.state} account={exampleAccountOf(deploymentId)} onOpenAccount={onOpenAccount} />
      <p data-testid="example-lead" className="px-1 text-[11px] text-ink">
        {deployment.strategy} is an example, so every figure below is an example.
      </p>
      <Part example title="Return against SPY" description={`Both since the deployment's first session, ${formatDate(book.first_session)}.`} testId="example-account">
        <AccountChart points={book.account} />
      </Part>
      <Part example title="Holdings" description="Gain is since entry. Distance to stop is measured from the last close." testId="example-holdings">
        <DataTable rows={book.holdings} columns={columns} viewId="dashboard-example-holdings" getRowId={(row) => row.symbol} {...TABLE} />
      </Part>
      <Part example title={`Orders for ${formatDate(book.next_session)}`} testId="example-orders">
        <DataTable rows={book.orders} columns={ORDER_COLUMNS} viewId="dashboard-example-orders" getRowId={(row) => `${row.side}-${row.symbol}`} {...TABLE} />
      </Part>
      <Part example title="Its market rules" testId="example-rules">
        <ExampleRules rules={book.market_rules} />
      </Part>
    </>
  );
}

export function DashboardView({
  asOf,
  onModeChange,
}: {
  /** The latest stored session: the date a symbol's stock view opens on. */
  asOf: string;
  onModeChange: (mode: StudioMode) => void;
}) {
  // The same paper deployments, read the same way, as Deploy's monitor (#896): one status for both.
  const { query: deploymentsQuery, runsQuery, deployments, nameOf } = useDeployments();
  const readiness = usePaperReadiness(runsQuery.data);
  const hidden = usePrivate();
  const [params, setParams] = useSearchParams();
  const opened = openedIn(params);
  // A new entry in the browser's history, so Back returns to what was open before.
  const setOpened = (next: Opened | null) => setParams((current) => withOpened(current, next));
  // The list's first-load state (#1000); a failed refetch keeps the rows on screen.
  const deploymentsStatus = panelStatus(deploymentsQuery, { what: "your paper deployments" });
  const none = deploymentsStatus.kind === "ready" && deployments.length === 0;
  const running = deployments.filter((d) => d.holds_slot);
  const stopped = deployments.filter((d) => !d.holds_slot);
  const openDeployment = (id: string) => setOpened({ kind: "deployment", id });
  const openAccount = (id: string) => setOpened({ kind: "account", id, byHand: false });
  const real = opened?.kind === "deployment" ? deployments.find((d) => d.deployment_id === opened.id) : undefined;
  // An account's example deployments always open; the example paper rows only while no deployment exists.
  const example = opened?.kind === "deployment" && !real && exampleDetail(opened.id) && (exampleAccountOf(opened.id) || none) ? opened.id : null;
  const account = opened?.kind === "account" ? EXAMPLE_ACCOUNTS.find((a) => a.account_id === opened.id) : undefined;
  // A deployment named in the address before the list has loaded.
  const waiting = opened?.kind === "deployment" && !real && !example && deploymentsStatus.kind !== "ready";
  const shown = real || example || account || waiting ? opened : null;

  // Focus follows the view: to the opened view's heading, and back to the row that opened it.
  const heading = useRef<HTMLHeadingElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const navigation = useNavigationType();
  const viewKey = waiting ? undefined : shown ? keyOf(shown) : null;
  const lastKey = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (viewKey === undefined) return;
    const last = lastKey.current;
    lastKey.current = viewKey;
    if (last === viewKey || (last === undefined && viewKey === null)) return;
    const from = last ? content.current?.querySelector<HTMLElement>(`[data-open-key="${last}"]`) : null;
    const row = from?.matches("button, a") ? from : from?.querySelector<HTMLElement>("button, a");
    if (row && (viewKey === null || navigation === "POP")) row.focus();
    else if (viewKey !== null) heading.current?.focus();
  }, [viewKey, navigation]);

  const privateHint = hidden
    ? "Your cash amounts and share counts are hidden on Dashboard and Deploy. Percentages and stock prices stay."
    : "Hide your cash amounts and share counts. Percentages and stock prices stay.";

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b bg-background px-3 py-1.5">
        <div className="[&_[data-orientation]]:hidden">
          <PageHeadline header="Dashboard" />
        </div>
        <About what="Dashboard">Your accounts and the deployments trading in them.</About>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant={hidden ? "secondary" : "outline"}
            aria-pressed={hidden}
            aria-label={hidden ? "Private: on" : "Private: off"}
            aria-describedby="dashboard-private-hint"
            title={privateHint}
            onClick={() => setPrivate(!hidden)}
          >
            {hidden ? "Private: on" : "Private: off"}
          </Button>
          <span id="dashboard-private-hint" className="sr-only">
            {privateHint}
          </span>
          {shown ? (
            <Button type="button" onClick={() => setOpened(null)} variant="outline" size="sm">
              All accounts and deployments
            </Button>
          ) : null}
          <Button type="button" onClick={() => onModeChange("deploy")} variant="outline" size="sm">
            Open Deploy
          </Button>
        </div>
      </header>

      {/* Remounted when Private changes, so no cell keeps an amount it drew before. */}
      <div ref={content} key={hidden ? "private" : "open"} className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2 sm:p-3">
        {waiting ? (
          <PanelState size="inline" testId="dashboard-deployments-state" status={deploymentsStatus} />
        ) : real ? (
          <RealDetail deployment={real} name={nameOf(real)} heading={heading} />
        ) : example ? (
          <ExampleDetail deploymentId={example} heading={heading} onOpenAccount={openAccount} />
        ) : account && opened?.kind === "account" ? (
          <AccountHoldings account={account} byHand={opened.byHand} asOf={asOf} heading={heading} onOpenDeployment={openDeployment} />
        ) : (
          <>
            {/* Real alerts only: with no deployment there is nothing it could list. */}
            {deployments.length > 0 ? <NeedsYou deployments={deployments} nameOf={nameOf} onOpen={openDeployment} /> : null}

            {/* Accounts are not served yet: this section is an example whether or not a deployment exists. */}
            <p data-testid="accounts-example-lead" className="px-1 text-[11px] text-ink">{ACCOUNTS_EXAMPLE_LEAD}</p>
            <Total accounts={EXAMPLE_ACCOUNTS} />
            <Part example title="Accounts" description={
                hidden
                  ? "An account shows its share of all accounts. Each row under it shows its share of that account."
                  : 'Each deployment and "Held by hand" row is part of the account above it, not added to it.'
              } testId="example-accounts">
              <PerformanceTable rows={accountRows(EXAMPLE_ACCOUNTS, setOpened)} first="Account" viewId="dashboard-accounts" shares />
            </Part>

            {/* Paper deployments only (ADR 0100 rule 1); the older local launcher's list is gone (#932). */}
            {deploymentsStatus.kind === "ready" && running.length > 0 ? (
              <Part title="Paper deployments" description="Paper deployments trade no real money, so they are never in the total or in an account's value." testId="dashboard-deployments-part">
                <div data-testid="dashboard-deployments">
                  <PerformanceTable rows={realRows(running, nameOf, openDeployment)} first="Deployment" viewId="dashboard-paper" withState={false} />
                </div>
              </Part>
            ) : (
              <PartLine title="Paper deployments" testId="dashboard-deployments-part">
                <About what="Paper deployments">Paper deployments trade no real money, so they are never in the total or in an account's value.</About>
                {deploymentsStatus.kind !== "ready" ? (
                  <PanelState size="inline" testId="dashboard-deployments-state" status={deploymentsStatus} />
                ) : deployments.length > 0 ? (
                  <Said>No paper deployment is running.</Said>
                ) : (
                  <>
                    <Said>No paper deployment yet.</Said>
                    {readiness.kind === "closed" ? (
                      // The runs and what each still needs are on Deploy (#949 point 2).
                      <>
                        <span data-testid="paper-closed" className="text-ink">
                          {readiness.text === NONE_APPROVED ? NONE_APPROVED_LEAD : readiness.text}
                        </span>
                        <Button type="button" onClick={() => onModeChange("deploy")} variant="outline" size="sm" className="h-10 sm:h-7">
                          Choose a run on Deploy
                        </Button>
                      </>
                    ) : readiness.kind === "unknown" ? (
                      <span data-testid="paper-closed" className="text-ink">{readiness.text}</span>
                    ) : readiness.kind === "checking" ? (
                      <span data-testid="paper-checking" className="text-ink-muted">{READINESS_CHECKING}</span>
                    ) : (
                      <Button type="button" onClick={() => onModeChange("deploy")} size="sm" className="h-10 sm:h-7">
                        Go to Deploy
                      </Button>
                    )}
                  </>
                )}
              </PartLine>
            )}
            {stopped.length > 0 ? (
              <Part quiet title="Stopped paper deployments" testId="dashboard-stopped">
                <PerformanceTable rows={realRows(stopped, nameOf, openDeployment)} first="Deployment" viewId="dashboard-paper-stopped" withState={false} />
              </Part>
            ) : null}

            {none ? (
              // Example rows only while no deployment exists: once one does, its row says what is not available.
              <>
                <p data-testid="paper-example-lead" className="px-1 text-[11px] text-ink">{PAPER_EXAMPLE_LEAD}</p>
                <Part example title="Example paper deployments" testId="example-paper">
                  <PerformanceTable rows={exampleRows(EXAMPLE_PAPER.filter((d) => d.running), openDeployment)} first="Deployment" viewId="dashboard-example-paper" />
                </Part>
                <Part example quiet title="Example stopped paper deployments" testId="example-stopped">
                  <PerformanceTable rows={exampleRows(EXAMPLE_PAPER.filter((d) => !d.running), openDeployment)} first="Deployment" viewId="dashboard-example-stopped" />
                </Part>
              </>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
