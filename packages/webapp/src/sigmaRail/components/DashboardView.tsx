import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { useNavigationType, useSearchParams } from "react-router-dom";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Area, AreaChart, CartesianGrid, ChartTooltip, Line, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { alertWords, fetchPaperDeployment, type PaperDeployment } from "../api/paperDeployments";
import { accountFigures, holdingFacts, latestUnconfirmed, leavesOutValues, notCountedIn, olderValuesIn, realAccounts, totalOf, totalReturnFrom, type Account, type HoldingFacts, type OlderValues } from "../dashboard/accountBook";
import { AccountsPanel, syncWords } from "../dashboard/AccountsPanel";
import { ACCOUNT_FIGURES, LAST_SESSION } from "../dashboard/AccountsTable";
import { keyOf, type Opened } from "../dashboard/accountsView";
import { holdingGain, returnsSinceStart, stopDistance, type AccountPoint, type Holding, type MarketRuleResult, type PendingOrder } from "../dashboard/deploymentBook";
import { EXAMPLE_PAPER, exampleAlertWords, exampleDetail, type ExampleDeployment } from "../dashboard/exampleDeployment";
import { useAccounts } from "../dashboard/useAccounts";
import { alertsNeedingWords, performanceOf, type Performance, type ValuePoint } from "../dashboard/performance";
import { useDeployments, useRulesRead, type RulesRead } from "../dashboard/useDeployments";
import { axisSpanDays, formatAxisDate, formatDate, formatMoney, formatPercent } from "../lib/format";
import { NONE_APPROVED, NONE_APPROVED_LEAD, READINESS_CHECKING, usePaperReadiness } from "../lib/paperReadiness";
import { isPrivate, ownMoney, ownShares, usePrivate } from "../lib/privacy";
import { MEASURES } from "../market/measures";
import { Sparkline } from "../market/Sparkline";
import type { StudioMode } from "../types";
import { About } from "./About";
import { DataTable, type GridColumn } from "./DataTable";
import { PanelState, panelStatus } from "./PanelState";
import { DeploymentMonitor, DeploymentRow } from "./PromotePanel";
import { V3TickerQuickLook } from "./strategyV3/V3TickerQuickLook";
import { TickerLink } from "./TickerLink";

export const EXAMPLE_LABEL = "Example figures";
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
  alerts: ReactNode;
};

function performanceColumns(first: string): GridColumn<PerformanceRow>[] {
  const figure = (read: (performance: Performance) => number | null) => (row: PerformanceRow) => (row.performance ? percentCell(read(row.performance)) : NOT_YET);
  const value = (row: PerformanceRow) => {
    if (!row.performance) return NOT_YET;
    return row.performance.value === null ? UNKNOWN_CELL : ownMoney(row.performance.value, { digits: 0 });
  };
  return [
    { id: "name", label: first, accessor: (row) => row.id, always: true, cell: (row) => row.name },
    { id: "state", label: "State", accessor: (row) => row.state, cell: (row) => row.state ?? "" },
    { id: "value", label: "Value", accessor: (row) => row.performance?.value, align: "right", cell: value },
    { id: "today", label: "Today", accessor: (row) => row.performance?.today, align: "right", cell: figure((p) => p.today) },
    { id: "since", label: "Return since start", accessor: (row) => row.performance?.since_start, align: "right", cell: figure((p) => p.since_start) },
    { id: "spy", label: "SPY, same dates", accessor: (row) => row.performance?.spy_since_start, align: "right", cell: figure((p) => p.spy_since_start) },
    { id: "drop", label: "Worst drop from a high", accessor: (row) => row.performance?.worst_drop, align: "right", cell: figure((p) => p.worst_drop) },
    { id: "line", label: "Return over time", accessor: () => null, cell: (row) => (row.performance ? <Sparkline values={row.performance.line} className="text-ink-muted" /> : null) },
    { id: "alerts", label: "Alerts", accessor: () => null, cell: (row) => row.alerts },
  ];
}

function PerformanceTable({ rows, first, viewId, withState = true }: { rows: PerformanceRow[]; first: string; viewId: string; withState?: boolean }) {
  // The same columns from one render to the next, so the table keeps its cells and what is in them.
  const columns = useMemo(() => performanceColumns(first).filter((column) => withState || column.id !== "state"), [first, withState]);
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

const Figure = ({ label, value }: { label: string; value: ReactNode }) => (
  <div className="min-w-0">
    <dt className="text-[11px] text-ink-muted">{label}</dt>
    <dd className="text-[15px] font-semibold tabular-nums text-ink">{value}</dd>
  </div>
);

/** The accounts together. Returns have deposits and withdrawals taken out. */
/** How old the values are that a total counts for accounts with no value on its latest session. */
export const olderValuesWords = (older: OlderValues): string =>
  older.accounts === 1 ? `1 account is counted at an older value, from ${formatDate(older.oldest)}.` : `${older.accounts} accounts are counted at older values; each row shows its date.`;

export function notCountedWords(missing: number, of: number): string {
  // Nothing can be counted: there is no total to be left out of.
  if (missing === of) return of === 1 ? "This account has no value yet." : "No account has a value yet.";
  return missing === 1 ? "1 account has no value yet and is left out." : `${missing} accounts have no value yet and are left out.`;
}

/** Said under the total when a counted account has a daily value its return can't include. */
export const UNCONFIRMED_WORDS = "A return reads Unknown while the latest daily value can't be confirmed from the account's records and closing prices.";
export const LEFT_OUT_WORDS = "Returns leave out earlier days whose daily value doesn't match the account's own records.";

function Total({ accounts }: { accounts: Account[] }) {
  const all = totalOf(accounts);
  // The value is the latest of every session; a return keeps to the sessions every account's records support.
  const from = totalReturnFrom(accounts);
  const points = from === null ? [] : all.filter((point) => point.date >= from);
  const leftOut = accounts.some(leavesOutValues);
  const unconfirmed = accounts.some(latestUnconfirmed);
  const older = olderValuesIn(accounts);
  // An account with no stored value adds nothing, so the total is named as the part it is.
  const missing = notCountedIn(accounts);
  const totalLabel = missing > 0 && missing < accounts.length ? `Total value, ${accounts.length - missing} of ${accounts.length} accounts` : "Total value";
  const performance = performanceOf(points);
  const value = all.length > 0 ? all[all.length - 1].value : null;
  const last = all[all.length - 1];
  const before = points.length > 1 ? points[points.length - 2] : undefined;
  const change = last && before && last.net_deposits !== null ? last.value - before.value - last.net_deposits : null;
  const changeNote = change === null || isPrivate() ? undefined : `${ownMoney(change, { digits: 0, sign: "always" })}, not counting deposits and withdrawals.`;
  // The session's date is in the label, so an older day is never read as today.
  const sessionLabel = last ? `${LAST_SESSION}, ${formatDate(last.date)}` : LAST_SESSION;
  return (
    <Part
      title="All accounts"
      description={
        <>
          Paper deployments are not part of this total.
          {changeNote ? ` ${LAST_SESSION}: ${changeNote}` : ""} SPY returned {percentCell(performance.spy_since_start)} over the same dates. Returns leave out deposits and
          withdrawals.
        </>
      }
      testId="total"
    >
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 px-3 py-1.5 sm:flex sm:flex-wrap sm:gap-x-10">
        <Figure label={totalLabel} value={value === null ? UNKNOWN_CELL : ownMoney(value, { digits: 0 })} />
        <Figure label={sessionLabel} value={percentCell(performance.today)} />
        <Figure label={points[0] ? `Return since ${formatDate(points[0].date)}` : "Return"} value={percentCell(performance.since_start)} />
        <Figure label="SPY, same dates" value={percentCell(performance.spy_since_start)} />
      </dl>
      {older ? (
        <p data-testid="total-older" className="px-3 pb-1.5 text-[11px] text-ink-muted">
          {olderValuesWords(older)}
        </p>
      ) : null}
      {unconfirmed ? (
        <p data-testid="total-unconfirmed" className="px-3 pb-1.5 text-[11px] text-ink-muted">
          {UNCONFIRMED_WORDS}
        </p>
      ) : null}
      {leftOut ? (
        <p data-testid="total-left-out" className="px-3 pb-1.5 text-[11px] text-ink-muted">
          {LEFT_OUT_WORDS}
        </p>
      ) : null}
      {missing > 0 ? (
        <p data-testid="total-missing" className="px-3 pb-1.5 text-[11px] text-ink-muted">
          {notCountedWords(missing, accounts.length)}
        </p>
      ) : null}
    </Part>
  );
}

function holdingColumns(asOf: string, pricedOn: string | null, onOpen: (ticker: string) => void, onOpenDeployment: (deploymentId: string) => void): GridColumn<HoldingFacts>[] {
  const columns: GridColumn<HoldingFacts>[] = [
    {
      id: "symbol",
      label: "Symbol",
      accessor: (row) => row.symbol,
      always: true,
      cell: (row) => (row.symbol === null ? UNKNOWN_CELL : <TickerLink ticker={row.symbol} asOf={asOf} onOpen={onOpen} className="inline-flex min-h-10 items-center sm:min-h-0" />),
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
    { id: "value", label: "Value", accessor: (row) => row.value, align: "right", cell: (row) => (row.value === null ? UNKNOWN_CELL : ownMoney(row.value, { digits: 0 })) },
    { id: "share", label: "Share of the account", accessor: (row) => row.share, align: "right", cell: (row) => (row.share === null ? UNKNOWN_CELL : formatPercent(row.share, { digits: 1 })) },
    // The holdings' change is of the session they are priced at, which the label names.
    { id: "today", label: pricedOn ? `${LAST_SESSION}, ${formatDate(pricedOn)}` : LAST_SESSION, accessor: (row) => row.today, align: "right", cell: (row) => percentCell(row.today) },
    { id: "gain", label: "Gain since bought", accessor: (row) => row.gain, align: "right", cell: (row) => percentCell(row.gain) },
    { id: "spy", label: "SPY since the same date", accessor: (row) => row.spy, align: "right", cell: (row) => percentCell(row.spy) },
  ];
  // With Private on the amount is not in the page at all; the share of the account stands for it.
  return isPrivate() ? columns.filter((column) => column.id !== "value") : columns;
}

/** Every holding of one account, with or without a deployment on it; or only those held by hand. */
function AccountHoldings({ account, synced, pricedOn, byHand, asOf, heading, onOpenDeployment }: { account: Account; synced: string; pricedOn: string | null; byHand: boolean; asOf: string; heading: Heading; onOpenDeployment: (deploymentId: string) => void }) {
  const [look, setLook] = useState<string | null>(null);
  const rows = holdingFacts(account, byHand);
  const open = useRef(onOpenDeployment);
  open.current = onOpenDeployment;
  const columns = useMemo(() => holdingColumns(asOf, pricedOn, setLook, (id) => open.current(id)), [asOf, pricedOn]);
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
      <Part
        heading={heading}
        title={byHand ? `${account.name}: held by hand` : account.name}
        description={byHand ? "Holdings that no deployment bought." : "Every holding, whether a deployment bought it or you did."}
        testId="account-holdings"
      >
        {byHand ? null : (
          <dl data-testid="account-figures" className="grid grid-cols-3 gap-x-4 gap-y-1 border-b px-3 py-1.5 sm:hidden">
            {ACCOUNT_FIGURES.filter((column) => !column.phone).map((column) => (
              <Figure key={column.label} label={column.label} value={column.cell(accountFigures(account), null, null)} />
            ))}
          </dl>
        )}
        <DataTable rows={rows} columns={columns} viewId="dashboard-account-holdings" getRowId={(row) => row.key} {...TABLE} />
        {byHand ? null : <p className="border-t px-3 py-1 text-[12px] text-ink-muted">{cash}</p>}
        <p data-testid="account-synced" className="border-t px-3 py-1 text-[11px] text-ink-muted">{synced}</p>
      </Part>
      {look ? (
        <V3TickerQuickLook ticker={look} asOf={asOf} tickers={[...new Set(rows.flatMap((row) => (row.symbol === null ? [] : [row.symbol])))]} row={null} fields={[]} onStep={setLook} onClose={() => setLook(null)} />
      ) : null}
    </>
  );
}

/** An opened deployment names itself and its state; every deployment is on paper, so none has an account to link to. */
function DeploymentHeading({ strategy, state, heading }: { strategy: string; state: string; heading: Heading }) {
  return (
    <div data-testid="deployment-heading">
      <h2 ref={heading} tabIndex={-1} data-testid="opened-heading" className="text-base font-semibold text-ink outline-none">
        {strategy}
      </h2>
      <p className="text-[12px] text-ink-muted">{state} on paper</p>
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

function ExampleDetail({ deploymentId, heading }: { deploymentId: string; heading: Heading }) {
  const found = exampleDetail(deploymentId);
  const columns = useMemo(deploymentHoldingColumns, []);
  if (!found) return null;
  const { deployment, book } = found;
  return (
    <>
      <DeploymentHeading heading={heading} strategy={deployment.strategy} state={deployment.state} />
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
  page = "dashboard",
  asOf,
  onModeChange,
}: {
  /** The Accounts page is the accounts table alone, with its search; an opened row is the same view on both. */
  page?: "dashboard" | "accounts";
  /** The latest stored session: the date a symbol's stock view opens on. */
  asOf: string;
  onModeChange: (mode: StudioMode) => void;
}) {
  // The same paper deployments, read the same way, as Deploy's monitor (#896): one status for both.
  const { query: deploymentsQuery, runsQuery, deployments, nameOf } = useDeployments();
  const readiness = usePaperReadiness(runsQuery.data);
  const hidden = usePrivate();
  const accountsRead = useAccounts();
  const { accounts } = accountsRead;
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
  const real = opened?.kind === "deployment" ? deployments.find((d) => d.deployment_id === opened.id) : undefined;
  // The example paper rows open only while no deployment exists.
  const example = opened?.kind === "deployment" && !real && none && exampleDetail(opened.id) ? opened.id : null;
  const account = opened?.kind === "account" ? accounts.find((a) => a.account_id === opened.id) : undefined;
  // A deployment named in the address before the list has loaded.
  const waitingDeployment = opened?.kind === "deployment" && !real && !example && deploymentsStatus.kind !== "ready";
  // The same for an account named in the address before the accounts have loaded.
  const waitingAccount = opened?.kind === "account" && accountsRead.state === "loading";
  const waiting = waitingDeployment || waitingAccount;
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

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      {/* Remounted when Private changes, so no cell keeps an amount it drew before. */}
      <div ref={content} key={hidden ? "private" : "open"} className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2 sm:p-3">
        {shown ? (
          <Button type="button" onClick={() => setOpened(null)} variant="outline" size="sm" className="h-10 sm:h-7">
            All accounts and deployments
          </Button>
        ) : null}
        {waitingAccount ? (
          <PanelState size="inline" testId="accounts-loading" status={{ kind: "loading", what: "your accounts", onRetry: accountsRead.retry }} />
        ) : waitingDeployment ? (
          <PanelState size="inline" testId="dashboard-deployments-state" status={deploymentsStatus} />
        ) : real ? (
          <RealDetail deployment={real} name={nameOf(real)} heading={heading} />
        ) : example ? (
          <ExampleDetail deploymentId={example} heading={heading} />
        ) : account && opened?.kind === "account" ? (
          <AccountHoldings account={account} synced={syncWords(accountsRead.synced_at, accountsRead.priced_on)} pricedOn={accountsRead.priced_on} byHand={opened.byHand} asOf={asOf} heading={heading} onOpenDeployment={openDeployment} />
        ) : page === "accounts" ? (
          <AccountsPanel page="accounts" onOpen={setOpened} />
        ) : (
          <>
            {/* Real alerts only: with no deployment there is nothing it could list. */}
            {deployments.length > 0 ? <NeedsYou deployments={deployments} nameOf={nameOf} onOpen={openDeployment} /> : null}

            {/* Real money only: a paper account is never in a total. No total without a real account: the accounts part says why. */}
            {realAccounts(accounts).length > 0 ? <Total accounts={realAccounts(accounts)} /> : null}
            <AccountsPanel page="dashboard" onOpen={setOpened} />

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
