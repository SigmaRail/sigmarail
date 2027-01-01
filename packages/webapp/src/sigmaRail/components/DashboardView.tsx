import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { useNavigationType, useSearchParams } from "react-router-dom";
import { useQueries } from "@tanstack/react-query";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { fetchPaperDeployment, type PaperDeployment } from "../api/paperDeployments";
import { accountFigures, holdingFacts, type Account, type HoldingFacts } from "../dashboard/accountBook";
import { AccountsPanel, syncWords } from "../dashboard/AccountsPanel";
import { ACCOUNT_FIGURES, LAST_SESSION } from "../dashboard/AccountsTable";
import { keyOf } from "../dashboard/accountsView";
import { BacktestsPart, IDLE_MS, LIVE_MS } from "../dashboard/BacktestsPart";
import { useWidth } from "../dashboard/columnsByWidth";
import { factsOf, NeedsYou, NOT_RECORDED, StrategyTable, type RecordRead, type StrategyRow } from "../dashboard/DeployedStrategies";
import { Part, PartLine, Said, TABLE, UNKNOWN_CELL, type Heading } from "../dashboard/parts";
import { useAccounts } from "../dashboard/useAccounts";
import { useDeployments, useRulesRead, type RulesRead } from "../dashboard/useDeployments";
import { formatDate, formatPercent } from "../lib/format";
import { NONE_APPROVED, NONE_APPROVED_LEAD, READINESS_CHECKING, usePaperReadiness } from "../lib/paperReadiness";
import { HIDDEN, isPrivate, ownMoney, usePrivate } from "../lib/privacy";
import { MEASURES } from "../market/measures";
import type { StudioMode } from "../types";
import { About } from "./About";
import { DataTable, type GridColumn } from "./DataTable";
import { PanelState, panelStatus } from "./PanelState";
import { DeploymentMonitor } from "./PromotePanel";
import { V3TickerQuickLook } from "./strategyV3/V3TickerQuickLook";
import { TickerLink } from "./TickerLink";

export const DEPLOYED_ABOUT = "Every deployed strategy trades on paper, with no real money.";
export const NONE_DEPLOYED = "No strategy is deployed.";
export const NONE_RUNNING = "No strategy is running.";
export const VALUE_NOT_SERVED = "This strategy's value over time is not available yet.";
export const HOLDINGS_NOT_SERVED = "This strategy's holdings are not available yet.";
export const HOLDS_NOTHING = "This strategy holds nothing.";
export const ORDERS_NOT_SERVED = "The next session's orders are not available yet.";
export const RULE_RESULTS_NOT_SERVED = "Whether each rule holds is not available yet.";

const UNKNOWN = "unknown";
const sessionDate = (value: string | null | undefined) => (value && /^\d{4}-\d{2}-\d{2}/.test(value) ? formatDate(value.slice(0, 10)) : UNKNOWN);

const NotServed = ({ children }: { children: ReactNode }) => <p className="px-3 py-2 text-[12px] text-ink-muted">{children}</p>;

const PERCENT = { digits: 1, sign: "always" } as const;
/** A figure of a served series: a missing one reads Unknown, never 0. */
const percentCell = (value: number | null) => (value === null ? UNKNOWN_CELL : formatPercent(value, PERCENT));
const shareOf = (part: number | null, whole: number | null) => (part !== null && whole !== null && whole > 0 ? part / whole : null);

/**
 * The row a page has open is in the address, so Back and a reload keep it. It is the name of a
 * thing, never an amount. Each page reads its own kind only: the Dashboard opens no account and
 * the Accounts page no deployment.
 */
function useOpened(kind: "account" | "deployment") {
  const [params, setParams] = useSearchParams();
  // A new entry in the browser's history, so Back returns to what was open before.
  const setOpened = (id: string | null) =>
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete(kind);
      if (id) next.set(kind, id);
      return next;
    });
  return [params.get(kind), setOpened] as const;
}

/**
 * Focus follows the view: to the opened view's heading, and back to the row that opened it.
 * `viewKey` is the opened view's name, null for the page's list and undefined while it loads.
 */
function useViewFocus(viewKey: string | null | undefined) {
  const heading = useRef<HTMLHeadingElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const navigation = useNavigationType();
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
  return { heading, content };
}

/** A page's frame: its list, or the opened view under a button that goes back to the list. */
function Page({ content, back, onBack, children }: { content: RefObject<HTMLDivElement | null>; back: string | null; onBack: () => void; children: ReactNode }) {
  const hidden = usePrivate();
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      {/* Remounted when Private changes, so no cell keeps an amount it drew before. */}
      <div ref={content} key={hidden ? "private" : "open"} className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2 sm:p-3">
        {back ? (
          <Button type="button" onClick={onBack} variant="outline" size="sm" className="h-10 sm:h-7">
            {back}
          </Button>
        ) : null}
        {children}
      </div>
    </div>
  );
}

// Asked for again as often as the backtest rows, so an alert or a session shows on an open page.
const detailOptions = (deploymentId: string, live: boolean) => ({
  queryKey: ["paper-deployment", deploymentId],
  queryFn: () => fetchPaperDeployment(deploymentId),
  staleTime: 10_000,
  refetchInterval: live ? LIVE_MS : IDLE_MS,
});

const Figure = ({ label, value }: { label: string; value: ReactNode }) => (
  <div className="min-w-0">
    <dt className="text-[11px] text-ink-muted">{label}</dt>
    <dd className="text-[15px] font-semibold tabular-nums text-ink">{value}</dd>
  </div>
);

function holdingColumns(asOf: string, pricedOn: string | null, onOpen: (ticker: string) => void): GridColumn<HoldingFacts>[] {
  const columns: GridColumn<HoldingFacts>[] = [
    {
      id: "symbol",
      label: "Symbol",
      accessor: (row) => row.symbol,
      always: true,
      cell: (row) => (row.symbol === null ? UNKNOWN_CELL : <TickerLink ticker={row.symbol} asOf={asOf} onOpen={onOpen} className="inline-flex min-h-10 items-center sm:min-h-0" />),
    },
    { id: "value", label: "Value", accessor: (row) => row.value, align: "right", cell: (row) => (row.value === null ? UNKNOWN_CELL : ownMoney(row.value, { digits: 0 })) },
    // With Private on, a value that is stored but has no share to stand for it is hidden; unknown is only a missing value.
    { id: "share", label: "Share of the account", accessor: (row) => row.share, align: "right", cell: (row) => (row.share === null ? (row.value !== null && isPrivate() ? HIDDEN : UNKNOWN_CELL) : formatPercent(row.share, { digits: 1 })) },
    // The holdings' change is of the session they are priced at, which the label names.
    { id: "today", label: pricedOn ? `${LAST_SESSION}, ${formatDate(pricedOn)}` : LAST_SESSION, accessor: (row) => row.today, align: "right", cell: (row) => percentCell(row.today) },
    { id: "gain", label: "Gain since bought", accessor: (row) => row.gain, align: "right", cell: (row) => percentCell(row.gain) },
  ];
  // With Private on the amount is not in the page at all; the share of the account stands for it.
  return isPrivate() ? columns.filter((column) => column.id !== "value") : columns;
}

/** Every holding of one account, its cash and when it was last synced. */
function AccountHoldings({ account, synced, pricedOn, asOf, heading }: { account: Account; synced: string; pricedOn: string | null; asOf: string; heading: Heading }) {
  const [look, setLook] = useState<string | null>(null);
  const rows = holdingFacts(account);
  const columns = useMemo(() => holdingColumns(asOf, pricedOn, setLook), [asOf, pricedOn]);
  const cashShare = shareOf(account.cash_outside_holdings, account.sessions[account.sessions.length - 1]?.total_equity ?? null);
  // With Private on the share stands for the amount; cash that has no share to show is hidden, not unknown.
  const cash =
    account.cash_outside_holdings === null
      ? "Cash is unknown."
      : isPrivate()
        ? `Cash is ${cashShare === null ? HIDDEN.toLowerCase() : `${formatPercent(cashShare, { digits: 1 })} of the account`}.`
        : `Cash is ${ownMoney(account.cash_outside_holdings, { digits: 0 })}${cashShare === null ? "" : `, ${formatPercent(cashShare, { digits: 1 })} of the account`}.`;
  return (
    <>
      <Part heading={heading} title={account.name} testId="account-holdings">
        <dl data-testid="account-figures" className="grid grid-cols-3 gap-x-4 gap-y-1 border-b px-3 py-1.5 sm:hidden">
          {ACCOUNT_FIGURES.filter((column) => !column.phone).map((column) => (
            <Figure key={column.label} label={column.label} value={column.cell(accountFigures(account), null, null)} />
          ))}
        </dl>
        <DataTable rows={rows} columns={columns} viewId="dashboard-account-holdings" getRowId={(row) => row.key} {...TABLE} />
        <p data-testid="account-cash" className="border-t px-3 py-1 text-[12px] text-ink-muted">{cash}</p>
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
      <h2 ref={heading} tabIndex={-1} data-testid="opened-heading" className="text-base outline-none font-semibold text-heading">
        {strategy}
      </h2>
      <p className="text-[12px] text-ink-muted">{state} on paper</p>
    </div>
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
        {rules.others > 0 ? `Its rules read ${rules.others} stored market ${rules.others === 1 ? "figure" : "figures"} that Studio doesn't chart yet.` : "This strategy's rules read no market measure."}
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

/** One deployment: what the runner says, its start, stop, alerts and sessions, and what is not served yet. */
function RealDetail({ deployment, name, nextSession, openPositions, heading }: { deployment: PaperDeployment; name: string | undefined; nextSession: string | null | undefined; openPositions: number | null | undefined; heading: Heading }) {
  const rules = useRulesRead(deployment);
  return (
    <>
      <DeploymentHeading heading={heading} strategy={name ?? NOT_RECORDED} state={deployment.holds_slot ? "Running" : "Stopped"} />
      <Card data-testid="dashboard-selected" className="p-3 shadow-none">
        <DeploymentMonitor deploymentId={deployment.deployment_id} summary={deployment} name={name} headed={false} />
      </Card>
      <PartLine title="Return against SPY" testId="dashboard-account">
        <Said>{VALUE_NOT_SERVED}</Said>
      </PartLine>
      <PartLine title="Holdings" testId="dashboard-holdings">
        <Said>{openPositions === 0 ? HOLDS_NOTHING : HOLDINGS_NOT_SERVED}</Said>
      </PartLine>
      <PartLine title={nextSession ? `Orders for ${sessionDate(nextSession)}` : "Orders for the next session"} testId="dashboard-orders">
        <Said>{ORDERS_NOT_SERVED}</Said>
      </PartLine>
      <Part title="Market rules" testId="dashboard-rules">
        <RulesReadList rules={rules} />
      </Part>
    </>
  );
}

/** The Accounts page: the stored accounts, and one account's holdings when its row is opened. Nothing of a deployment. */
function AccountsPage({ asOf }: { asOf: string }) {
  const read = useAccounts();
  const [opened, setOpened] = useOpened("account");
  const account = opened ? read.accounts.find((a) => a.account_id === opened) : undefined;
  // An account named in the address before the accounts have loaded.
  const waiting = opened !== null && read.state === "loading";
  const { heading, content } = useViewFocus(waiting ? undefined : account ? keyOf("account", account.account_id) : null);
  return (
    <Page content={content} back={account || waiting ? "All accounts" : null} onBack={() => setOpened(null)}>
      {waiting ? (
        <PanelState size="inline" testId="accounts-loading" status={{ kind: "loading", what: "your accounts", onRetry: read.retry }} />
      ) : account ? (
        <AccountHoldings account={account} synced={syncWords(read.snapshot_at, read.priced_on)} pricedOn={read.priced_on} asOf={asOf} heading={heading} />
      ) : (
        <AccountsPanel onOpen={setOpened} />
      )}
    </Page>
  );
}

/** How to deploy a first strategy: what stands in the way, or the way to Deploy. */
function FirstDeployment({ runs, onModeChange }: { runs: Parameters<typeof usePaperReadiness>[0]; onModeChange: (mode: StudioMode) => void }) {
  const readiness = usePaperReadiness(runs);
  if (readiness.kind === "closed") {
    // The runs and what each still needs are on Deploy.
    return (
      <>
        <span data-testid="paper-closed" className="text-ink">
          {readiness.text === NONE_APPROVED ? NONE_APPROVED_LEAD : readiness.text}
        </span>
        <Button type="button" onClick={() => onModeChange("deploy")} variant="outline" size="sm" className="h-10 sm:h-7">
          Choose a run on Deploy
        </Button>
      </>
    );
  }
  if (readiness.kind === "unknown") return <span data-testid="paper-closed" className="text-ink">{readiness.text}</span>;
  if (readiness.kind === "checking") return <span data-testid="paper-checking" className="text-ink-muted">{READINESS_CHECKING}</span>;
  return (
    <Button type="button" onClick={() => onModeChange("deploy")} size="sm" className="h-10 sm:h-7">
      Go to Deploy
    </Button>
  );
}

/**
 * The Dashboard: the deployed strategies, running first, then the backtests that are running or
 * waiting; one strategy's own view when its row is opened. No account is here.
 */
function DeploymentsPage({ onModeChange }: { onModeChange: (mode: StudioMode) => void }) {
  // The same paper deployments, read the same way, as Deploy's monitor: one status for both.
  const { query: deploymentsQuery, runsQuery, deployments, nameOf } = useDeployments();
  const [opened, openDeployment] = useOpened("deployment");
  // The list's first-load state; a failed refetch keeps the rows on screen.
  const deploymentsStatus = panelStatus(deploymentsQuery, { what: "your deployed strategies" });
  // Each deployment's own record: its sessions, its positions and its alerts.
  const read = useQueries({ queries: deployments.map((d) => detailOptions(d.deployment_id, Boolean(d.holds_slot))) });
  const records: RecordRead[] = deployments.map((deployment, i) => ({ deployment, name: nameOf(deployment), record: read[i]?.data, failed: Boolean(read[i]?.isError) }));
  const rowOf = ({ deployment, name, record, failed }: RecordRead): StrategyRow => ({ deployment, name, facts: factsOf(record, failed) });
  const running = records.filter((r) => r.deployment.holds_slot).map(rowOf);
  const stopped = records.filter((r) => !r.deployment.holds_slot).map(rowOf);
  const real = opened ? records.find((r) => r.deployment.deployment_id === opened) : undefined;
  // A deployment named in the address before the list has loaded.
  const waiting = opened !== null && !real && deploymentsStatus.kind !== "ready";
  const shown = real || waiting ? opened : null;
  const { heading, content } = useViewFocus(waiting ? undefined : shown ? keyOf("deployment", shown) : null);
  // The room the tables have, which is less than the window's while Learn is open.
  const { ref: measured, width } = useWidth();
  return (
    <Page content={content} back={shown ? "All deployments" : null} onBack={() => openDeployment(null)}>
      {waiting ? (
        <PanelState size="inline" testId="dashboard-deployments-state" status={deploymentsStatus} />
      ) : real ? (
        <RealDetail deployment={real.deployment} name={real.name} nextSession={real.record?.next_session} openPositions={real.record?.open_positions} heading={heading} />
      ) : (
        <div ref={measured} className="space-y-2">
          <NeedsYou records={records} onOpen={openDeployment} />

          {deploymentsStatus.kind === "ready" && running.length > 0 ? (
            <Part title="Deployed strategies" description={DEPLOYED_ABOUT} testId="dashboard-deployments-part">
              <div data-testid="dashboard-deployments">
                <StrategyTable rows={running} width={width} onOpen={openDeployment} viewId="dashboard-paper" />
              </div>
            </Part>
          ) : (
            <PartLine title="Deployed strategies" testId="dashboard-deployments-part">
              <About what="Deployed strategies">{DEPLOYED_ABOUT}</About>
              {deploymentsStatus.kind !== "ready" ? (
                <PanelState size="inline" testId="dashboard-deployments-state" status={deploymentsStatus} />
              ) : deployments.length > 0 ? (
                <Said>{NONE_RUNNING}</Said>
              ) : (
                <>
                  <Said>{NONE_DEPLOYED}</Said>
                  <FirstDeployment runs={runsQuery.data} onModeChange={onModeChange} />
                </>
              )}
            </PartLine>
          )}
          {stopped.length > 0 ? (
            <Part quiet title="Stopped" testId="dashboard-stopped">
              <StrategyTable stopped rows={stopped} width={width} onOpen={openDeployment} viewId="dashboard-paper-stopped" />
            </Part>
          ) : null}

          <BacktestsPart width={width} />
        </div>
      )}
    </Page>
  );
}

export function DashboardView({
  page = "dashboard",
  asOf,
  onModeChange,
}: {
  /** Two pages that share nothing but their frame: the Dashboard is the deployed strategies, Accounts the stored accounts. */
  page?: "dashboard" | "accounts";
  /** The latest stored session: the date a symbol's stock view opens on. */
  asOf: string;
  onModeChange: (mode: StudioMode) => void;
}) {
  return page === "accounts" ? <AccountsPage asOf={asOf} /> : <DeploymentsPage onModeChange={onModeChange} />;
}
