import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { PaperDeployment } from "../../api/paperDeployments";
import "../../index.css";
import type { BacktestRunSummary } from "../../types";
import { MonitorView } from "../MonitorView";
import { StageBar } from "../StageBar";

/*
 * Paper deployments in states staging can't show today (#942, #947): a stop and sell that gave up
 * (liquidation_failed) with the runner's alert, and a running deployment whose version now fails
 * the gate's check (version_check). Fixture records only: staging has no deployment, and only a
 * person may start one, on an approved run.
 */

const IR = "strat-fixture";
const now = Date.now();
const ago = (minutes: number) => new Date(now - minutes * 60_000).toISOString();

const RUN: BacktestRunSummary = {
  run_id: "79dbfb8b-0000-4000-8000-000000000001",
  ir_id: IR,
  spec_title: "Trend template breakout",
  status: "done",
  schedule: { decide: "before_open", minutes: 30, title: "Trade at the open" },
};

const base: PaperDeployment = {
  deployment_id: "d1d1d1d1-0000-4000-8000-000000000001",
  ir_id: IR,
  approval_run_id: RUN.run_id,
  status: "registered",
  requested_action: "start",
  requested_at: ago(60 * 24),
  runner_status: "running",
  container_name: "sigmarail-live-d1d1d1d1",
  heartbeat_at: ago(1),
  created_at: ago(60 * 24),
  stopped_at: null,
  strategy_content_hash: "24258416aa00bb11cc22dd33ee44ff55",
  configuration: { account_profile_id: "acct-paper-1" },
};

const RUNNING_FAILS_CHECK: PaperDeployment = {
  ...base,
  version_check: { code: "risk_sign_off_withdrawn", message: "Not approved for paper: Risk withdrew its sign-off on this run's limits." },
};

const SALE_GAVE_UP: PaperDeployment = {
  ...base,
  deployment_id: "d2d2d2d2-0000-4000-8000-000000000002",
  strategy_content_hash: "9ac2c4f40e5b8e541be6f3c8b7bbbac6",
  requested_action: "stop_and_liquidate",
  requested_at: ago(40),
  runner_status: "liquidation_failed",
  heartbeat_at: ago(2),
  version_check: null,
};

/** The runner's exact give-up alert (paper_runner._sale_failed, after MAX_SALE_TRIES = 3) for a missing key. */
const GAVE_UP_ALERT =
  "stop and sell: nothing was sold and the runner stopped trying after 3 failed tries: the keys file has no keys for paper account 'acct-paper-1'. The account still holds its positions and open orders. Add the account's keys to the runner's keys file, then ask for another stop and sell.";

function client(deployments: PaperDeployment[]): QueryClient {
  const c = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  c.setQueryData(["paper-deployments"], deployments);
  c.setQueryData(["backtest-runs", "deploy"], [RUN]);
  c.setQueryData(["backtest-runs", "stages", IR], [RUN]);
  c.setQueryData(["promotion-gate", RUN.run_id, IR], { ok: false, code: "risk_sign_off_withdrawn", message: "Not approved for paper: Risk withdrew its sign-off on this run's limits." });
  c.setQueryData(["paper-deployment", SALE_GAVE_UP.deployment_id], {
    ...SALE_GAVE_UP,
    alerts: [{ at: ago(2), source: "runner", kind: "liquidation_failed", message: GAVE_UP_ALERT, ticker: null, session: null }],
  });
  return c;
}

function Frame({ deployments, children }: { deployments: PaperDeployment[]; children: ReactNode }) {
  return (
    <QueryClientProvider client={client(deployments)}>
      <div className="flex h-[640px] max-w-4xl flex-col bg-background text-ink">{children}</div>
    </QueryClientProvider>
  );
}

export default { title: "SigmaRail/Paper deployments (#942)" };

export const MonitorRows = () => (
  <Frame deployments={[RUNNING_FAILS_CHECK, SALE_GAVE_UP]}>
    <MonitorView onModeChange={() => undefined} />
  </Frame>
);
MonitorRows.storyName = "Monitor: a failing version check, and a sale that gave up";

export const StageBarFailingCheck = () => (
  <Frame deployments={[RUNNING_FAILS_CHECK]}>
    <div className="p-4">
      <StageBar irId={IR} current="paper" />
    </div>
  </Frame>
);
StageBarFailingCheck.storyName = "Stage bar: running, sign-off withdrawn";
