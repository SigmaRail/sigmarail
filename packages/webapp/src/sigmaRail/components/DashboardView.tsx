import { useMemo, useState, type ReactNode } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { PageHeadline } from "@sb/webapp-core/components/pageHeadline";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { Area, AreaChart, CartesianGrid, ChartTooltip, Line, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { alertWords, fetchPaperDeployment, type PaperDeployment } from "../api/paperDeployments";
import { holdingFacts, totalOf, type Account, type HoldingFacts } from "../dashboard/accountBook";
import { holdingGain, returnsSinceStart, stopDistance, type AccountPoint, type Holding, type MarketRuleResult, type PendingOrder } from "../dashboard/deploymentBook";
import { EXAMPLE_ACCOUNTS, EXAMPLE_PAPER, exampleDetail, type ExampleDeployment } from "../dashboard/exampleDeployment";
import { alertsNeedingWords, performanceOf, type Performance, type ValuePoint } from "../dashboard/performance";
import { useDeployments, useRulesRead, type RulesRead } from "../dashboard/useDeployments";
import { axisSpanDays, formatAxisDate, formatDate, formatMoney, formatPercent } from "../lib/format";
import { NONE_APPROVED, NONE_APPROVED_LEAD, READINESS_CHECKING, usePaperReadiness } from "../lib/paperReadiness";
import { HIDDEN, isPrivate, ownMoney, ownShares, setPrivate, usePrivate } from "../lib/privacy";
import { MEASURES } from "../market/measures";
import { Sparkline } from "../market/Sparkline";
import type { StudioMode } from "../types";
import { DataTable, type GridColumn } from "./DataTable";
import { PanelState, panelStatus } from "./PanelState";
import { DeploymentMonitor, DeploymentRow } from "./PromotePanel";
import { V3TickerQuickLook } from "./strategyV3/V3TickerQuickLook";
import { TickerLink } from "./TickerLink";

export const EXAMPLE_LABEL = "Example figures";
export const ACCOUNTS_EXAMPLE_LEAD = "Accounts are not connected yet, so the total and the accounts below show invented figures.";
export const PAPER_EXAMPLE_LEAD = "No paper deployment exists yet, so the rows below show invented figures.";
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
function Part({ title, description, example = false, quiet = false, testId, children }: { title: string; description?: string; example?: boolean; quiet?: boolean; testId: string; children: ReactNode }) {
  return (
    <Card data-testid={testId} className={`overflow-hidden p-0 shadow-none ${quiet ? "opacity-70" : ""}`}>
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
  return isPrivate() ? `${side}, number of shares hidden` : `${side} ${ownShares(order.quantity, { digits: 0 })} shares`;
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
    { id: "since", label: "Return", accessor: (row) => row.performance?.since_start, align: "right", cell: figure((p) => p.since_start) },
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

const NameButton = ({ children, onClick, indent = false, strong = false }: { children: ReactNode; onClick: () => void; indent?: boolean; strong?: boolean }) => (
  <Button type="button" variant="link" size="sm" onClick={onClick} className={`h-auto p-0 text-left text-[12px] ${indent ? "ml-4" : ""} ${strong ? "font-semibold" : "font-normal"}`}>
    {children}
  </Button>
);

const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

/** What the page shows instead of the list: one deployment, or one account's holdings. */
type Opened = { kind: "real" | "example"; id: string } | { kind: "account"; id: string; byHand: boolean };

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
  return (
    <Part title="Needs you" description="Alerts that need a person, across your deployments." testId="dashboard-needs-you">
      {items.length > 0 ? (
        <ul>
          {items.map((item) => (
            <li key={item.key} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-3 py-2 last:border-b-0 sm:px-4">
              <span className="min-w-0 text-[12px] text-ink">{item.text}</span>
              <Button type="button" size="sm" variant="outline" onClick={() => onOpen(item.deploymentId)}>
                Open the deployment
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <NotServed>{checking ? "Checking your deployments' alerts…" : failed ? "The alerts of a deployment couldn't be loaded." : "Nothing needs you."}</NotServed>
      )}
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
        needing === 0 ? "No alert needs you" : alertsNeedingWords(needing),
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
      <div className="min-w-56">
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
    name: <NameButton onClick={() => onOpen(d.deployment_id)}>{d.strategy}</NameButton>,
    state: d.state,
    performance: performanceOf(d.sessions),
    alerts: alertsNeedingWords(d.alerts_needing_person),
  }));
}

/** Each account, then its parts under it. A part's value is a share of its account's, never added to it. */
function accountRows(accounts: Account[], onOpen: (opened: Opened) => void): PerformanceRow[] {
  const total = lastOf(totalOf(accounts));
  return accounts.flatMap((account) => {
    const value = lastOf(account.sessions);
    return [
      {
        id: account.account_id,
        name: (
          <NameButton strong onClick={() => onOpen({ kind: "account", id: account.account_id, byHand: false })}>
            {account.name}
          </NameButton>
        ),
        state: null,
        performance: performanceOf(account.sessions),
        share: shareOf(value, total),
        alerts: null,
      },
      ...account.parts.map((part): PerformanceRow => ({
        id: `${account.account_id}-${part.deployment_id ?? "by-hand"}`,
        name:
          part.kind === "by_hand" ? (
            <NameButton indent onClick={() => onOpen({ kind: "account", id: account.account_id, byHand: true })}>
              Held by hand
            </NameButton>
          ) : (
            <NameButton indent onClick={() => onOpen({ kind: "example", id: part.deployment_id! })}>
              {part.strategy ?? "Strategy not recorded"}
            </NameButton>
          ),
        state: part.state,
        performance: performanceOf(part.sessions),
        share: shareOf(lastOf(part.sessions), value),
        alerts: part.kind === "by_hand" ? null : alertsNeedingWords(part.alerts_needing_person),
      })),
    ];
  });
}

const Figure = ({ label, value, note }: { label: string; value: string; note?: string }) => (
  <div className="min-w-0">
    <dt className="text-[11px] text-ink-muted">{label}</dt>
    <dd className="text-lg font-semibold text-ink">{value}</dd>
    {note ? <dd className="text-[11px] text-ink-muted">{note}</dd> : null}
  </div>
);

/** The accounts together. Returns have deposits and withdrawals taken out. */
function Total({ accounts }: { accounts: Account[] }) {
  const points = totalOf(accounts);
  const performance = performanceOf(points);
  const last = points[points.length - 1];
  const before = points[points.length - 2];
  const change = last && before ? last.value - before.value - last.net_deposits : null;
  const todayNote = change === null || isPrivate() ? undefined : `${ownMoney(change, { digits: 0, sign: "always" })} without deposits and withdrawals`;
  return (
    <Part example title="All accounts" description="Paper deployments are not part of this total." testId="example-total">
      <dl className="grid gap-4 p-3 sm:grid-cols-3 sm:p-4">
        <Figure label="Total value" value={performance.value === null ? UNKNOWN_CELL : ownMoney(performance.value, { digits: 0 })} />
        <Figure label="Today" value={percentCell(performance.today)} note={todayNote} />
        <Figure
          label={points[0] ? `Return since ${formatDate(points[0].date)}` : "Return"}
          value={percentCell(performance.since_start)}
          note={`SPY ${percentCell(performance.spy_since_start)} over the same dates. Deposits and withdrawals are taken out.`}
        />
      </dl>
    </Part>
  );
}

function holdingColumns(asOf: string, onOpen: (ticker: string) => void): GridColumn<HoldingFacts>[] {
  const columns: GridColumn<HoldingFacts>[] = [
    {
      id: "symbol",
      label: "Symbol",
      accessor: (row) => row.symbol,
      always: true,
      cell: (row) => <TickerLink ticker={row.symbol} asOf={asOf} onOpen={onOpen} />,
    },
    { id: "value", label: "Value", accessor: (row) => row.value, align: "right", cell: (row) => ownMoney(row.value, { digits: 0 }) },
    { id: "share", label: "Share of the account", accessor: (row) => row.share, align: "right", cell: (row) => (row.share === null ? UNKNOWN_CELL : formatPercent(row.share, { digits: 1 })) },
    { id: "today", label: "Today", accessor: (row) => row.today, align: "right", cell: (row) => percentCell(row.today) },
    { id: "gain", label: "Gain since bought", accessor: (row) => row.gain, align: "right", cell: (row) => percentCell(row.gain) },
    { id: "spy", label: "SPY since the same date", accessor: (row) => row.spy, align: "right", cell: (row) => percentCell(row.spy) },
    { id: "held", label: "Held by", accessor: (row) => row.held_by, cell: (row) => row.held_by ?? "By hand" },
  ];
  // With Private on the amount is not in the page at all; the share of the account stands for it.
  return isPrivate() ? columns.filter((column) => column.id !== "value") : columns;
}

/** Every holding of one account, with or without a deployment on it; or only those held by hand. */
function AccountHoldings({ account, byHand, asOf }: { account: Account; byHand: boolean; asOf: string }) {
  const [look, setLook] = useState<string | null>(null);
  const rows = holdingFacts(account, byHand);
  const columns = useMemo(() => holdingColumns(asOf, setLook), [asOf]);
  const value = lastOf(account.sessions);
  const cashShare = shareOf(account.cash, value);
  const cash =
    account.cash === null
      ? "Its cash is unknown."
      : isPrivate()
        ? `Cash is ${cashShare === null ? UNKNOWN : formatPercent(cashShare, { digits: 1 })} of the account.`
        : `Cash is ${ownMoney(account.cash, { digits: 0 })}${cashShare === null ? "" : `, ${formatPercent(cashShare, { digits: 1 })} of the account`}.`;
  return (
    <>
      <Part
        example
        title={byHand ? `${account.name}: held by hand` : `${account.name}: holdings`}
        description={byHand ? "The holdings no deployment bought." : "Every holding, whether a deployment bought it or you did."}
        testId="example-account-holdings"
      >
        <DataTable rows={rows} columns={columns} viewId="dashboard-account-holdings" getRowId={(row) => `${row.symbol}-${row.held_by ?? "by-hand"}`} {...TABLE} />
        {byHand ? null : <p className="border-t px-3 py-2 text-[12px] text-ink-muted sm:px-4">{cash}</p>}
      </Part>
      {look ? (
        <V3TickerQuickLook ticker={look} asOf={asOf} tickers={[...new Set(rows.map((row) => row.symbol))]} row={null} fields={[]} onStep={setLook} onClose={() => setLook(null)} />
      ) : null}
    </>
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
function RealDetail({ deployment, name }: { deployment: PaperDeployment; name: string | undefined }) {
  const rules = useRulesRead(deployment);
  const detail = useQuery(detailOptions(deployment.deployment_id)).data;
  const positions = detail?.open_positions;
  return (
    <>
      <Card data-testid="dashboard-selected" className="p-3 shadow-none sm:p-4">
        <DeploymentMonitor deploymentId={deployment.deployment_id} summary={deployment} name={name} />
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
        <RulesReadList rules={rules} />
      </Part>
    </>
  );
}

function ExampleDetail({ deploymentId }: { deploymentId: string }) {
  const found = exampleDetail(deploymentId);
  if (!found) return null;
  const { deployment, book } = found;
  return (
    <>
      <p data-testid="example-lead" className="text-[12px] text-ink">
        {deployment.strategy} is an invented deployment, so every part below shows invented figures.
      </p>
      <Part example title="Account value against SPY" description={`Each as its return since the deployment's first session, ${formatDate(book.first_session)}.`} testId="example-account">
        <AccountChart points={book.account} />
      </Part>
      <Part example title="Holdings" description="Gain is since entry. Distance to stop is measured from the last close." testId="example-holdings">
        <DataTable rows={book.holdings} columns={HOLDING_COLUMNS} viewId="dashboard-example-holdings" getRowId={(row) => row.symbol} {...TABLE} />
      </Part>
      <Part example title="The next session's orders" description={`For the session of ${formatDate(book.next_session)}.`} testId="example-orders">
        <DataTable rows={book.orders} columns={ORDER_COLUMNS} viewId="dashboard-example-orders" getRowId={(row) => `${row.side}-${row.symbol}`} {...TABLE} />
      </Part>
      <Part example title="Market rules it reads" testId="example-rules">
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
  const [opened, setOpened] = useState<Opened | null>(null);
  // The list's first-load state (#1000); a failed refetch keeps the rows on screen.
  const deploymentsStatus = panelStatus(deploymentsQuery, { what: "your paper deployments" });
  const none = deploymentsStatus.kind === "ready" && deployments.length === 0;
  const running = deployments.filter((d) => d.holds_slot);
  const stopped = deployments.filter((d) => !d.holds_slot);
  const openReal = (id: string) => setOpened({ kind: "real", id });
  const openExample = (id: string) => setOpened({ kind: "example", id });
  const real = opened?.kind === "real" ? deployments.find((d) => d.deployment_id === opened.id) : undefined;
  const account = opened?.kind === "account" ? EXAMPLE_ACCOUNTS.find((a) => a.account_id === opened.id) : undefined;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-end justify-between gap-3 border-b bg-background px-3 py-3 sm:px-4">
        <div className="flex flex-wrap items-end gap-3">
          <PageHeadline header="Dashboard" subheader="Your accounts, and the deployments trading in them." className="space-y-1" />
          <Button type="button" size="sm" variant={hidden ? "secondary" : "outline"} aria-pressed={hidden} title="Hides your money amounts and share counts on this page, and shows percentages instead." onClick={() => setPrivate(!hidden)}>
            {hidden ? "Private: on" : "Private: off"}
          </Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {opened ? (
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
      <div key={hidden ? "private" : "open"} className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 sm:p-4">
        {opened?.kind === "real" && real ? (
          <RealDetail deployment={real} name={nameOf(real)} />
        ) : opened?.kind === "example" ? (
          <ExampleDetail deploymentId={opened.id} />
        ) : opened?.kind === "account" && account ? (
          <AccountHoldings account={account} byHand={opened.byHand} asOf={asOf} />
        ) : (
          <>
            <NeedsYou deployments={deployments} nameOf={nameOf} onOpen={openReal} />

            {/* Accounts are not served yet: this section is an example whether or not a deployment exists. */}
            <p data-testid="accounts-example-lead" className="text-[12px] text-ink">{ACCOUNTS_EXAMPLE_LEAD}</p>
            <Total accounts={EXAMPLE_ACCOUNTS} />
            <Part example title="Accounts" description="Each account, with its running deployments and what is held by hand under it. A part's value is a share of its account's." testId="example-accounts">
              <PerformanceTable rows={accountRows(EXAMPLE_ACCOUNTS, setOpened)} first="Account" viewId="dashboard-accounts" shares />
            </Part>

            {/* Paper deployments only (ADR 0100 rule 1); the older local launcher's list is gone (#932). */}
            <Part title="Paper deployments" description="Never part of the total above or of an account's value." testId="dashboard-deployments-part">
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
              ) : running.length === 0 ? (
                <NotServed>No deployment is running.</NotServed>
              ) : (
                <div data-testid="dashboard-deployments">
                  <PerformanceTable rows={realRows(running, nameOf, openReal)} first="Deployment" viewId="dashboard-paper" withState={false} />
                </div>
              )}
            </Part>
            {stopped.length > 0 ? (
              <Part quiet title="Stopped deployments" testId="dashboard-stopped">
                <PerformanceTable rows={realRows(stopped, nameOf, openReal)} first="Deployment" viewId="dashboard-paper-stopped" withState={false} />
              </Part>
            ) : null}

            {none ? (
              // Example rows only while no deployment exists: once one does, its row says what is not available.
              <>
                <p data-testid="paper-example-lead" className="text-[12px] text-ink">{PAPER_EXAMPLE_LEAD}</p>
                <Part example title="Paper deployments" description="Running deployments, one row each." testId="example-paper">
                  <PerformanceTable rows={exampleRows(EXAMPLE_PAPER.filter((d) => d.running), openExample)} first="Deployment" viewId="dashboard-example-paper" />
                </Part>
                <Part example quiet title="Stopped deployments" testId="example-stopped">
                  <PerformanceTable rows={exampleRows(EXAMPLE_PAPER.filter((d) => !d.running), openExample)} first="Deployment" viewId="dashboard-example-stopped" />
                </Part>
              </>
            ) : null}
          </>
        )}
      </div>
    </div>
  );
}
