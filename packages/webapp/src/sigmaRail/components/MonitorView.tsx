import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { fetchLiveDeploymentStatus, fetchLocalLiveRuntime } from '../api/live';
import { fetchBacktestRuns } from '../api/backtests';
import { READINESS_CHECKING, usePaperReadiness } from '../lib/paperReadiness';
import { fetchPaperDeployments, holdsSlot } from '../api/paperDeployments';
import { DeploymentRow } from './PromotePanel';
import type { LiveDeploymentStatus, StrategyDecisionEvent, StudioMode } from '../types';
import { PageHeadline } from '@sb/webapp-core/components/pageHeadline';
import { Button } from '@sb/webapp-core/components/ui/button';
import { StockIntrospectionPanel } from './workbench/StockIntrospectionPanel';
import { Card } from '@sb/webapp-core/components/ui/card';
import { Badge } from '@sb/webapp-core/components/ui/badge';
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from '@sb/webapp-core/components/ui/alert';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@sb/webapp-core/components/ui/table';

function snapshotAgeLabel(timestamp: string): string {
  const parsed = Date.parse(timestamp);
  if (!Number.isFinite(parsed)) return 'age unavailable';
  const ageMs = Math.max(0, Date.now() - parsed);
  const minutes = Math.floor(ageMs / 60_000);
  if (minutes < 60) return `${minutes}m old`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours}h old`;
  return `${Math.floor(hours / 24)}d old`;
}

export function MonitorView({
  onModeChange,
  onOpenDeployment,
}: {
  onModeChange: (mode: StudioMode) => void;
  /** Opens Deploy with this deployment selected; without it a row opens Deploy. */
  onOpenDeployment?: (deploymentId: string) => void;
}) {
  const [selectedHolding, setSelectedHolding] = useState<{
    deploymentId: string;
    ticker: string;
    marketPrice?: number | string;
    snapshotAt: string;
    asOfDate: string;
  } | null>(null);
  // The same paper deployments, read the same way, as Deploy's monitor (#896): one status for both.
  const deploymentsQuery = useQuery({
    queryKey: ['paper-deployments'],
    queryFn: () => fetchPaperDeployments(50),
    refetchInterval: (query) => ((query.state.data ?? []).some(holdsSlot) ? 10_000 : false),
  });
  const runsQuery = useQuery({
    queryKey: ['backtest-runs', 'deploy'],
    queryFn: () => fetchBacktestRuns({ limit: 30, status: 'done' }),
  });
  const readiness = usePaperReadiness(runsQuery.data);
  const strategyNames: Record<string, string> = {};
  for (const run of runsQuery.data ?? []) if (run.ir_id && run.spec_title) strategyNames[run.ir_id] = run.spec_title;
  const runtimeQuery = useQuery({
    queryKey: ['local-live-runtime'],
    queryFn: fetchLocalLiveRuntime,
    refetchInterval: (query) =>
      (query.state.data?.active_count ?? 0) > 0 ||
      query.state.data?.status === 'external_running'
        ? 10_000
        : false,
  });

  const deployments = deploymentsQuery.data ?? [];
  // Nothing registered: the registry answered and lists no deployment.
  const nothingDeployed = deploymentsQuery.isSuccess && deployments.length === 0;
  const localDeployments = runtimeQuery.data?.deployments ?? [];
  const localRuntimeDeployment = runtimeQuery.data?.deployment;
  const monitoredDeployments =
    localDeployments.length > 0
      ? localDeployments
      : localRuntimeDeployment?.status === 'external_running'
        ? [localRuntimeDeployment]
        : [];
  const selectedStatusQuery = useQuery<LiveDeploymentStatus>({
    queryKey: ['live-deployment-status', selectedHolding?.deploymentId],
    queryFn: () => fetchLiveDeploymentStatus(selectedHolding!.deploymentId),
    enabled: Boolean(selectedHolding?.deploymentId),
  });
  const selectedSnapshot = selectedStatusQuery.data?.latest_snapshot ?? {};
  const selectedDecisionEvents = Array.isArray(selectedSnapshot.decision_events)
    ? selectedSnapshot.decision_events as StrategyDecisionEvent[]
    : [];
  const selectedStrategyHash = typeof selectedSnapshot.strategy_content_hash === 'string'
    ? selectedSnapshot.strategy_content_hash
    : typeof selectedStatusQuery.data?.spec_summary?.ir_content_hash === 'string'
      ? selectedStatusQuery.data.spec_summary.ir_content_hash
      : null;
  const selectedAsOf = typeof selectedSnapshot.as_of === 'string'
    ? selectedSnapshot.as_of.slice(0, 10)
    : selectedHolding?.asOfDate ?? new Date().toISOString().slice(0, 10);
  const decisionStartDate = new Date(`${selectedAsOf}T00:00:00Z`);
  decisionStartDate.setUTCDate(decisionStartDate.getUTCDate() - 30);
  const selectedDecisionStart = decisionStartDate.toISOString().slice(0, 10);
  const snapshotAge = selectedHolding ? snapshotAgeLabel(selectedHolding.snapshotAt) : 'age unavailable';

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-end justify-between gap-3 border-b bg-background px-3 py-3 sm:px-4">
        <PageHeadline
          header="Monitor"
          subheader="Review live runtime health, portfolio metrics, and recent deployments."
          className="space-y-1"
        />
        <Button
          type="button"
          onClick={() => onModeChange('deploy')}
          variant="outline"
          size="sm"
        >
          Deploy settings
        </Button>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 sm:p-4">
        <Card className="overflow-hidden p-0 shadow-none">
          <div className="border-b px-3 py-2.5 sm:px-4">
            <h3 className="text-sm font-semibold">Runtime performance</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">
              From the older local launcher, which is being retired. Paper deployments started from Deploy are listed below.
            </p>
          </div>
          {runtimeQuery.isLoading ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">
              Checking local deployments…
            </p>
          ) : runtimeQuery.isError && nothingDeployed ? (
            // With nothing deployed, an unreadable runtime status means nothing to monitor (#869);
            // the error shows only when there is a deployment whose runtime can't be read.
            <p data-testid="monitor-nothing-deployed" className="px-4 py-8 text-center text-sm text-muted-foreground">
              Nothing deployed yet.
            </p>
          ) : runtimeQuery.isError ? (
            <div className="p-3 sm:p-4">
              <Alert variant="destructive">
                <AlertTitle>Runtime status is unavailable</AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
                  <span>{(runtimeQuery.error as Error).message}</span>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void runtimeQuery.refetch()}
                    disabled={runtimeQuery.isFetching}
                  >
                    Retry
                  </Button>
                </AlertDescription>
              </Alert>
            </div>
          ) : monitoredDeployments.length === 0 ? (
            <p data-testid="monitor-nothing-deployed" className="px-4 py-8 text-center text-sm text-muted-foreground">
              {nothingDeployed ? "Nothing deployed yet." : "No deployment is running. Start one from Deploy to see its performance here."}
            </p>
          ) : (
            <ul>
              {monitoredDeployments.map((deployment, index) => {
                const metrics = deployment.metrics;
                const runtimeStats = metrics?.runtime_statistics ?? {};
                const summaryStats = metrics?.summary_statistics ?? {};
                const headlineKeys = [
                  'Equity',
                  'Return',
                  'Net Profit',
                  'Unrealized',
                  'Fees',
                  'Drawdown',
                ];
                const headline = headlineKeys
                  .map(
                    (key) =>
                      [key, runtimeStats[key] ?? summaryStats[key]] as const,
                  )
                  .filter((entry): entry is readonly [string, string] =>
                    Boolean(entry[1]),
                  );
                return (
                  <li
                    key={
                      deployment.deployment_id ??
                      `${deployment.project}-${index}`
                    }
                    className="border-b px-3 py-3 last:border-b-0 sm:px-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-medium">
                          {deployment.ir_id ?? 'LEAN algorithm'}
                        </div>
                        <div className="mt-0.5 break-all font-mono text-xs text-muted-foreground">
                          {metrics?.algorithm_id ??
                            deployment.account_name ??
                            'Algorithm ID pending'}
                          {deployment.account_name
                            ? ` · ${deployment.account_name}`
                            : ''}
                        </div>
                      </div>
                      <Badge variant="muted" className="shrink-0">
                        {deployment.container_status ??
                          deployment.status ??
                          'unknown'}
                      </Badge>
                    </div>

                    {metrics ? (
                      <>
                        <div className="mt-2 text-xs text-muted-foreground">
                          LEAN snapshot:{' '}
                          {new Date(metrics.as_of).toLocaleString()}
                        </div>
                        <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                          {headline.map(([label, value]) => (
                            <div
                              key={label}
                              className="rounded-md border bg-card px-2.5 py-2"
                            >
                              <div className="text-xs text-muted-foreground">
                                {label}
                              </div>
                              <div
                                className="mt-1 truncate font-mono text-sm font-medium"
                                title={value}
                              >
                                {value}
                              </div>
                            </div>
                          ))}
                        </div>

                        {metrics.holdings.length > 0 ? (
                          <div className="mt-3 overflow-x-auto">
                            <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-ink-faint">
                              Holdings
                            </div>
                            <ul
                              data-testid="monitor-holdings-mobile"
                              className="grid gap-2 sm:hidden"
                            >
                              {metrics.holdings.slice(0, 8).map((holding) => (
                                <li
                                  key={holding.symbol}
                                  className="rounded-md border bg-card px-3 py-2.5"
                                >
                                  <div className="flex items-center justify-between gap-3">
                                    <button type="button" className="font-mono text-sm font-semibold underline-offset-2 hover:underline" onClick={() => {
                                      const snapshotAt = metrics.as_of;
                                      setSelectedHolding({
                                        deploymentId: deployment.deployment_id ?? '',
                                        ticker: holding.symbol,
                                        marketPrice: holding.market_price,
                                        snapshotAt,
                                        asOfDate: snapshotAt.slice(0, 10),
                                      });
                                    }}>
                                      {holding.symbol} <span aria-hidden="true">↗</span>
                                    </button>
                                    <span className="text-xs text-muted-foreground">
                                      Qty {holding.quantity ?? '—'}
                                    </span>
                                  </div>
                                  <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
                                    <div>
                                      <dt className="text-muted-foreground">
                                        Market value
                                      </dt>
                                      <dd className="mt-0.5 font-mono tabular-nums">
                                        {holding.market_value ?? '—'}
                                      </dd>
                                    </div>
                                    <div>
                                      <dt className="text-muted-foreground">
                                        Unrealized P&amp;L
                                      </dt>
                                      <dd className="mt-0.5 font-mono tabular-nums">
                                        {holding.unrealized_pnl ?? '—'}
                                      </dd>
                                    </div>
                                  </dl>
                                </li>
                              ))}
                            </ul>
                            <div
                              data-testid="monitor-holdings-table"
                              className="hidden sm:block"
                            >
                              <Table containerClassName="rounded-md border">
                                <TableHeader>
                                  <TableRow>
                                    <TableHead className="h-9 px-3 text-xs">
                                      Symbol
                                    </TableHead>
                                    <TableHead className="h-9 px-3 text-xs">
                                      Qty
                                    </TableHead>
                                    <TableHead className="h-9 px-3 text-xs">
                                      Market value
                                    </TableHead>
                                    <TableHead className="h-9 px-3 text-xs">
                                      Unrealized P&amp;L
                                    </TableHead>
                                  </TableRow>
                                </TableHeader>
                                <TableBody>
                                  {metrics.holdings
                                    .slice(0, 8)
                                    .map((holding) => (
                                      <TableRow key={holding.symbol}>
                                        <TableCell className="px-3 py-2 font-mono text-xs">
                                        <button type="button" className="font-mono underline-offset-2 hover:underline" onClick={() => {
                                          const snapshotAt = metrics.as_of;
                                          setSelectedHolding({
                                            deploymentId: deployment.deployment_id ?? '',
                                            ticker: holding.symbol,
                                            marketPrice: holding.market_price,
                                            snapshotAt,
                                            asOfDate: snapshotAt.slice(0, 10),
                                          });
                                        }}>{holding.symbol}</button>
                                        </TableCell>
                                        <TableCell className="px-3 py-2 text-xs">
                                          {holding.quantity ?? '—'}
                                        </TableCell>
                                        <TableCell className="px-3 py-2 text-xs">
                                          {holding.market_value ?? '—'}
                                        </TableCell>
                                        <TableCell className="px-3 py-2 text-xs">
                                          {holding.unrealized_pnl ?? '—'}
                                        </TableCell>
                                      </TableRow>
                                    ))}
                                </TableBody>
                              </Table>
                            </div>
                          </div>
                        ) : null}

                        {metrics.recent_orders.length > 0 ? (
                          <div className="mt-3 text-xs text-muted-foreground">
                            Recent orders:{' '}
                            {metrics.recent_orders
                              .slice(0, 5)
                              .map(
                                (order) =>
                                  `${order.symbol ?? '?'} ${order.status ?? 'unknown'}`,
                              )
                              .join(' · ')}
                          </div>
                        ) : null}
                      </>
                    ) : (
                      <p className="mt-2 text-sm text-muted-foreground">
                        No performance snapshot is available for this deployment
                        yet.
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Card>

        <Card className="overflow-hidden p-0 shadow-none">
          <div className="border-b px-3 py-2.5 sm:px-4">
            <h3 className="text-sm font-semibold">Paper deployments</h3>
            <p className="mt-0.5 text-xs text-muted-foreground">
              What the paper runner last said about each one. Its alerts, skipped sessions and Stop are on Deploy.
            </p>
          </div>
          {deploymentsQuery.isLoading ? (
            <p className="px-4 py-6 text-sm text-muted-foreground">Loading…</p>
          ) : deploymentsQuery.isError ? (
            <div className="p-3 sm:p-4">
              <Alert variant="destructive">
                <AlertTitle>Paper deployments can't be read just now</AlertTitle>
                <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
                  <span>{(deploymentsQuery.error as Error).message}</span>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void deploymentsQuery.refetch()}
                    disabled={deploymentsQuery.isFetching}
                  >
                    Retry
                  </Button>
                </AlertDescription>
              </Alert>
            </div>
          ) : deployments.length === 0 ? (
            <div className="px-4 py-8 text-center">
              <p className="text-sm text-muted-foreground">
                Nothing deployed yet.
              </p>
              {readiness.kind === 'closed' || readiness.kind === 'unknown' ? (
                <p data-testid="paper-closed" className="mx-auto mt-2 max-w-md text-[12px] text-ink">{readiness.text}</p>
              ) : readiness.kind === 'checking' ? (
                <p data-testid="paper-checking" className="mx-auto mt-2 max-w-md text-[12px] text-ink-muted">{READINESS_CHECKING}</p>
              ) : (
                <Button
                  type="button"
                  onClick={() => onModeChange('deploy')}
                  className="mt-3"
                  size="sm"
                >
                  Go to Deploy
                </Button>
              )}
            </div>
          ) : (
            <ul data-testid="monitor-paper-deployments">
              {deployments.map((d) => (
                <li key={d.deployment_id}>
                  <DeploymentRow
                    deployment={d}
                    name={d.ir_id ? strategyNames[d.ir_id] : undefined}
                    selected={false}
                    onSelect={() => (onOpenDeployment ? onOpenDeployment(d.deployment_id) : onModeChange('deploy'))}
                  />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      {selectedHolding ? (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/50" role="presentation" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setSelectedHolding(null);
        }}>
          <aside className="h-[100dvh] w-full border-l border-line bg-surface shadow-2xl sm:w-[min(92vw,42rem)] lg:w-[min(58vw,52rem)]" aria-label={`${selectedHolding.ticker} live stock review`}>
            {selectedStatusQuery.isLoading ? (
              <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Loading strategy evidence…</div>
            ) : selectedStatusQuery.isError ? (
              <div className="p-5 text-sm text-destructive">Could not load deployment evidence: {(selectedStatusQuery.error as Error).message}</div>
            ) : (
              <StockIntrospectionPanel
                ticker={selectedHolding.ticker}
                asOfDate={selectedAsOf}
                onClose={() => setSelectedHolding(null)}
                decisionEvents={selectedDecisionEvents.filter((event) => event.ticker.toUpperCase() === selectedHolding.ticker.toUpperCase())}
                decisionStart={selectedDecisionStart}
                decisionEnd={selectedAsOf}
                strategyHash={selectedStrategyHash}
                sourceLabel="Live deployment evidence"
                contextLabel={`ClickHouse daily research context · as of ${selectedAsOf}`}
                markContext={{
                  label: `LEAN broker mark · ${snapshotAge}`,
                  value: selectedHolding.marketPrice == null ? '—' : String(selectedHolding.marketPrice),
                  timestamp: selectedHolding.snapshotAt,
                }}
              />
            )}
          </aside>
        </div>
      ) : null}
    </div>
  );
}
