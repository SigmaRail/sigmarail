import { useQuery } from '@tanstack/react-query';
import { PageHeadline } from '@sb/webapp-core/components/pageHeadline';
import { Button } from '@sb/webapp-core/components/ui/button';
import { Card } from '@sb/webapp-core/components/ui/card';
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from '@sb/webapp-core/components/ui/alert';
import { fetchBacktestRuns } from '../api/backtests';
import { NONE_APPROVED, NONE_APPROVED_LEAD, READINESS_CHECKING, usePaperReadiness } from '../lib/paperReadiness';
import { fetchPaperDeployments, holdsSlot } from '../api/paperDeployments';
import type { StudioMode } from '../types';
import { DeploymentRow } from './PromotePanel';

export function MonitorView({
  onModeChange,
  onOpenDeployment,
}: {
  onModeChange: (mode: StudioMode) => void;
  /** Opens Deploy with this deployment selected; without it a row opens Deploy. */
  onOpenDeployment?: (deploymentId: string) => void;
}) {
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
  const deployments = deploymentsQuery.data ?? [];

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-background">
      <header className="flex shrink-0 flex-wrap items-end justify-between gap-3 border-b bg-background px-3 py-3 sm:px-4">
        <PageHeadline
          header="Monitor"
          subheader="Watch your paper deployments: what the paper runner last said about each one."
          className="space-y-1"
        />
        <Button
          type="button"
          onClick={() => onModeChange('deploy')}
          variant="outline"
          size="sm"
        >
          Open Deploy
        </Button>
      </header>

      {/* Paper deployments only (ADR 0100 rule 1); the older local launcher's list is gone (#932). */}
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 sm:p-4">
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
              {readiness.kind === 'closed' ? (
                // Monitor has no run list: the runs and what each still needs are on Deploy (#949 point 2).
                <>
                  <p data-testid="paper-closed" className="mx-auto mt-2 max-w-md text-[12px] text-ink">
                    {readiness.text === NONE_APPROVED ? NONE_APPROVED_LEAD : readiness.text}
                  </p>
                  <Button type="button" onClick={() => onModeChange('deploy')} className="mt-3" variant="outline" size="sm">
                    Choose a run on Deploy
                  </Button>
                </>
              ) : readiness.kind === 'unknown' ? (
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
    </div>
  );
}
