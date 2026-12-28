import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { PaperDeployment } from "../../api/paperDeployments";
import "../../index.css";
import { LearnProvider } from "../../learn/LearnProvider";
import { LearnSurface } from "../../learn/LearnSurface";
import type { BacktestRunSummary, PromotionGateResult } from "../../types";
import { MonitorView } from "../MonitorView";
import { PromotePanel } from "../PromotePanel";
import { StageBar } from "../StageBar";

/*
 * Paper deployments in states staging can't show today (#942, #947, #963): a stop and sell that gave
 * up (liquidation_failed) with the runner's alert, one the broker refused that waits to be tried
 * again (liquidate_failed), and a running deployment whose version now fails the gate's check
 * (version_check). Each carries the states the backend serves for it (ADR 0103 rule 2). Fixture
 * records only: staging has no deployment, and only a person may start one, on an approved run.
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
  starting_cash: 100000,
  account_type: "cash",
  holds_slot: true,
  ended: false,
  holds_account: false,
  sale_pending: false,
  can_start: true,
  can_sell: false,
};

const RUNNING_FAILS_CHECK: PaperDeployment = {
  ...base,
  version_check: {
    code: "validator_rejected",
    message:
      "Not approved for paper: the Validator review rejected this version. Change the strategy, run a new backtest and have the new version reviewed. Or, while this is still the strategy's saved version, the workspace's owner can override the rejection in the editor, under Sign-offs and decisions.",
  },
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
  holds_slot: false,
  ended: true,
};

/** A stop and sell the broker refused: still "stopped", the sale pending, a retry waiting (#958). */
const SALE_RETRY_WAITING: PaperDeployment = {
  ...base,
  deployment_id: "d3d3d3d3-0000-4000-8000-000000000003",
  strategy_content_hash: "5f1e0c2a9b8d7c6e5f4a3b2c1d0e9f8a",
  requested_action: "stop_and_liquidate",
  requested_at: ago(20),
  runner_status: "stopped",
  heartbeat_at: ago(1),
  version_check: null,
  holds_slot: false,
  ended: true,
  sale_pending: true,
  open_positions: 4,
  paper_record: "available",
  alerts: [{ at: ago(15), source: "runner", kind: "liquidate_failed", message: "The sale failed: account restricted. The runner tries again in 15 minutes.", ticker: null, session: null }],
  skipped_sessions: [],
};

/** The gate's served answer for a run whose version has no accept: Risk isn't one of paper's areas (ADR 0149). */
const NO_ACCEPT: PromotionGateResult = {
  ok: false,
  code: "validator_accept_missing",
  message: "Not approved for paper yet: this version has no Validator review. Have someone try to prove this version's backtest wrong, then record an accept or a reject. If you work alone, that can be you. It is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.",
  checks: [
    { area: "validator", title: "Validator review", passed: false, code: "validator_accept_missing", message: "This version has no Validator review yet.",
      next: "Have someone try to prove this version's backtest wrong, then record an accept or a reject. If you work alone, that can be you. It is recorded outside Studio, through an AI assistant connected to SigmaRail MCP.", actor: "validator_review", recorded: null },
    { area: "costs", title: "Trading costs", passed: true, code: null, message: "This run's trading costs are stated.", next: null, actor: null, recorded: null },
  ],
};

/** Both areas missing: a standing rejection, and a run whose costs aren't on record. */
const REJECTED_NO_COSTS: PromotionGateResult = {
  ok: false,
  code: "validator_rejected",
  message: RUNNING_FAILS_CHECK.version_check!.message,
  checks: [
    { area: "validator", title: "Validator review", passed: false, code: "validator_rejected", message: "The Validator review rejected this version.",
      next: "Change the strategy, run a new backtest and have the new version reviewed. Or, while this is still the strategy's saved version, the workspace's owner can override the rejection in the editor, under Sign-offs and decisions.",
      actor: "you", recorded: { at: "2026-12-10T15:30:00Z", by: "Validator" } },
    { area: "costs", title: "Trading costs", passed: false, code: "costs_not_stated", message: "This run's trading costs haven't been stated.",
      next: "Run a new backtest of this version; every new run states its trading costs.", actor: "you", recorded: null },
  ],
};

/** The approval records couldn't be read: nothing was checked, and Deploy says so first. */
const UNREAD: PromotionGateResult = {
  ok: false,
  code: "not_promoted",
  message: "Not approved for paper: this run's approval records couldn't be read. Try again in a minute.",
  checks: [
    { area: "validator", title: "Validator review", passed: false, code: "not_promoted", message: "This run's approval records couldn't be read.", next: "Try again in a minute.", actor: "you", recorded: null },
    { area: "costs", title: "Trading costs", passed: false, code: "not_promoted", message: "Not checked, because this run's approval records couldn't be read.", next: "Try again in a minute.", actor: "you", recorded: null },
  ],
};

const APPROVED: PromotionGateResult = { ok: true };

/** The runner's exact give-up alert (paper_runner._sale_failed, after MAX_SALE_TRIES = 3) for a missing key. */
const GAVE_UP_ALERT =
  "stop and sell: nothing was sold and the runner stopped trying after 3 failed tries: the keys file has no keys for paper account 'acct-paper-1'. The account still holds its positions and open orders. Add the account's keys to the runner's keys file, then ask for another stop and sell.";

function client(deployments: PaperDeployment[], gate: PromotionGateResult): QueryClient {
  const c = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchInterval: false } } });
  c.setQueryData(["paper-deployments"], deployments);
  c.setQueryData(["backtest-runs", "deploy"], [RUN]);
  c.setQueryData(["backtest-runs", "stages", IR], [RUN]);
  c.setQueryData(["promotion-gate", RUN.run_id, IR], gate);
  c.setQueryData(["paper-deployment", SALE_RETRY_WAITING.deployment_id], SALE_RETRY_WAITING);
  c.setQueryData(["paper-deployment", SALE_GAVE_UP.deployment_id], {
    ...SALE_GAVE_UP,
    alerts: [{ at: ago(2), source: "runner", kind: "liquidation_failed", message: GAVE_UP_ALERT, ticker: null, session: null }],
  });
  return c;
}

function Frame({ deployments, gate = NO_ACCEPT, children }: { deployments: PaperDeployment[]; gate?: PromotionGateResult; children: ReactNode }) {
  return (
    <QueryClientProvider client={client(deployments, gate)}>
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
StageBarFailingCheck.storyName = "Stage bar: running, its version rejected in Validator review";

export const DeployRetryWaiting = () => (
  <Frame deployments={[SALE_RETRY_WAITING]}>
    <PromotePanel />
  </Frame>
);
DeployRetryWaiting.storyName = "Deploy: a refused sale waiting to be tried again, and the gate's checks";

/** The chosen run in each state of paper's approval: exactly two lines, never Risk's (#1574). */
export const DeployNoAccept = () => (
  <Frame deployments={[]}>
    <PromotePanel />
  </Frame>
);
DeployNoAccept.storyName = "Deploy: no Validator review yet";

export const DeployRejectedNoCosts = () => (
  <Frame deployments={[RUNNING_FAILS_CHECK]} gate={REJECTED_NO_COSTS}>
    <PromotePanel />
  </Frame>
);
DeployRejectedNoCosts.storyName = "Deploy: rejected and costs not stated, with the lapse warning on a running deployment";

export const DeployRecordsUnread = () => (
  <Frame deployments={[]} gate={UNREAD}>
    <PromotePanel />
  </Frame>
);
DeployRecordsUnread.storyName = "Deploy: the approval records couldn't be read";

export const DeployApproved = () => (
  <Frame deployments={[]} gate={APPROVED}>
    <PromotePanel />
  </Frame>
);
DeployApproved.storyName = "Deploy: approved (Deploy to paper opens the review dialog)";

/** The page beside the open Learn panel, at the window's own size: check it at 1024×768 (#1574). */
export const DeployLearnOpen = () => (
  <QueryClientProvider client={client([RUNNING_FAILS_CHECK], REJECTED_NO_COSTS)}>
    <LearnProvider content={{ topics: {} }} tours={[]} userId="deploy-learn-story" route="deploy" navigate={() => undefined} initialEnabled>
      <div className="flex h-screen flex-col bg-background text-ink">
        <LearnSurface>
          <PromotePanel />
        </LearnSurface>
      </div>
    </LearnProvider>
  </QueryClientProvider>
);
DeployLearnOpen.storyName = "Deploy: beside the open Learn panel, with the lapse warning";
