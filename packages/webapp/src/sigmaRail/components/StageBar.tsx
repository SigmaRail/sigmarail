import { Popover, PopoverContent, PopoverTrigger } from "@sb/webapp-core/components/ui/popover";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { fetchBacktestRuns } from "../api/backtests";
import {
  failingVersionCheck,
  fetchPaperDeployments,
  versionCheckChip,
  versionCheckNext,
  type VersionCheck,
} from "../api/paperDeployments";
import { AT_CLOSE, type DeployVerdict } from "../lib/deployVerdict";
import { usePaperReadiness, type PaperReadiness } from "../lib/paperReadiness";
import type { BacktestRunSummary } from "../types";

export type StageId = "strategy" | "backtests" | "paper" | "live";

export type Stage = {
  id: StageId;
  title: string;
  /** Where the strategy is in this stage, in a few words. */
  state: string;
  /** How a strategy gets into this stage, and who does it. */
  reachedBy: string;
  /** What lets the strategy into the next stage, and who decides; null for the last stage. */
  gate: string | null;
  /** reached: the strategy is in or past this stage; open: it may enter; closed: not yet. */
  status: "reached" | "open" | "closed";
};

const BACKTESTS_GATE = "Paper needs a finished run with its trading costs stated, and a Validator review that accepted that version. The workspace's owner can override a rejection.";

/** What comes next once a run passes the paper check, by where it is said. The words are agreed in #1602. */
const APPROVED_NEXT = {
  runPage: "This run is approved for paper. A person starts it on Deploy.",
  deploy: "This run is approved for paper. A person starts it below.",
  strategy: "A finished run of this strategy is approved for paper. A person starts that run's version on Deploy.",
};

/** How many of the newest deployments are read, of every strategy. */
const DEPLOYMENTS_READ = 50;

/** What is known of a strategy's deployments; partial: the list came back full, so an older one may be missing. */
type DeploymentsKnown = "loading" | "failed" | "partial" | "read";

/**
 * The four stages of one strategy (#929): Strategy → Backtests → Paper → Live, each with its state,
 * how it is reached and what gets past it. A person promotes a strategy to paper; an agent can only stop it.
 */
export function stagesFor({
  saved,
  runs,
  readiness,
  paperRunning,
  paperEver,
  deployments,
  runsFailed = false,
  paperLapse = null,
  shownRun,
}: {
  saved: boolean;
  runs: BacktestRunSummary[] | undefined;
  readiness: PaperReadiness;
  paperRunning: number;
  paperEver: number;
  deployments: DeploymentsKnown;
  /** The runs couldn't be read; without them, `runs` undefined means they are loading. */
  runsFailed?: boolean;
  /** What changed on a running deployment's version since it started (#942), or null. */
  paperLapse?: VersionCheck | null;
  /** The page's own run: its check alone says whether it is approved, not another run's (#1602). */
  shownRun?: { approved: boolean; page: "runPage" | "deploy" };
}): Stage[] {
  const done = (runs ?? []).filter((run) => run.status === "done");
  const finished = done.length;
  // Paper trades at the open only: runs at the close are never checked, so they never approve (#929 review 1).
  const atOpen = done.filter((run) => run.schedule?.decide !== "at_close").length;
  const onlyAtClose = finished > 0 && atOpen === 0;
  const approved = readiness.kind === "open" && atOpen > 0;
  const approvedPlace = shownRun ? (shownRun.approved ? shownRun.page : null) : approved ? "strategy" : null;
  const neverDeployed = deployments === "read" && paperEver === 0;
  // A strategy that has or had a deployment, or may have, isn't told to start one.
  const approvedNext = approvedPlace && neverDeployed ? APPROVED_NEXT[approvedPlace] : null;
  // What isn't known reads as unknown, never as "Not deployed" (#1606).
  const unread =
    deployments === "failed" || (runs === undefined && runsFailed)
      ? "Couldn't check"
      : deployments === "loading" || runs === undefined
        ? "Checking…"
        : null;
  return [
    {
      id: "strategy",
      title: "Strategy",
      state: saved ? "Written" : "Not saved",
      reachedBy: "You or an agent writes and saves it.",
      gate: "Run a backtest of it. You or an agent can.",
      status: "reached",
    },
    {
      id: "backtests",
      title: "Backtests",
      state: runs === undefined ? "Checking…" : finished === 0 ? "No runs yet" : `${finished} run${finished === 1 ? "" : "s"}`,
      reachedBy: "You or an agent runs a backtest of the saved strategy.",
      gate: approvedNext ?? (onlyAtClose ? AT_CLOSE : BACKTESTS_GATE),
      status: finished > 0 ? "reached" : saved ? "open" : "closed",
    },
    {
      id: "paper",
      title: "Paper",
      state:
        paperRunning > 0
          ? `Running${paperRunning > 1 ? ` (${paperRunning})` : ""}${paperLapse ? `, ${versionCheckChip(paperLapse)}` : ""}`
          : paperEver > 0
            ? "Stopped"
            : unread
              ? unread
              : finished === 0
                ? neverDeployed
                  ? "Not deployed"
                  : "Couldn't check"
                : onlyAtClose
                  ? "Not at the close"
                  : readiness.kind === "checking"
                    ? "Checking…"
                    : readiness.kind === "unknown"
                      ? "Couldn't check"
                      : approved
                        ? "Approved"
                        : "Not approved",
      reachedBy: "A person starts a deployment of an approved run. Anyone, agents too, can stop it.",
      gate: paperRunning > 0 && paperLapse ? versionCheckNext(paperLapse) : "Live trading isn't built yet.",
      status: paperEver > 0 ? "reached" : approved ? "open" : "closed",
    },
    {
      id: "live",
      title: "Live",
      state: "Not built",
      reachedBy: "Live trading isn't built yet.",
      gate: null,
      status: "closed",
    },
  ];
}

/** On the run page, the run's own paper verdict says the Paper stage (#929 review 2). */
const VERDICT_STATE: Record<DeployVerdict["kind"], string> = {
  can_deploy: "Can deploy",
  checking: "Checking…",
  check_failed: "Couldn't check",
  at_close: "Not at the close",
  gate_failed: "Not approved",
};

/** The stage that holds the strategy back: the last one it reached. Its gate is what comes next. */
function lastReached(stages: Stage[]): Stage {
  const reached = stages.filter((stage) => stage.status === "reached");
  return reached[reached.length - 1] ?? stages[0]!;
}

const MARK: Record<Stage["status"], string> = { reached: "✓", open: "○", closed: "–" };
const STATUS_WORDS: Record<Stage["status"], string> = { reached: "reached", open: "open to it", closed: "not yet" };

/**
 * One stage bar for a strategy on the editor, run and Deploy pages (#929): one row of chips and one
 * "Next:" line. Each chip's "Got here by" and "To go on" open on click.
 */
export function StageBar({
  irId,
  saved = true,
  current,
  paper,
  runsHref,
}: {
  irId: string | null | undefined;
  saved?: boolean;
  current: StageId;
  /** The run page's own run: its verdict says Paper and the next step, and its action sits beside it. */
  paper?: { verdict: DeployVerdict; action?: ReactNode; next?: string | null };
  /** The run list filtered to this strategy; the Backtests chip leads there (#949 point 3). */
  runsHref?: string;
}) {
  const id = irId?.trim() ?? "";
  const runsQuery = useQuery({
    queryKey: ["backtest-runs", "stages", id],
    queryFn: () => fetchBacktestRuns({ irId: id, limit: 30, status: "done" }),
    enabled: Boolean(id),
    staleTime: 60_000,
  });
  // The same list, under the same key, as Deploy and Monitor read.
  const deploymentsQuery = useQuery({
    queryKey: ["paper-deployments"],
    queryFn: () => fetchPaperDeployments(DEPLOYMENTS_READ),
    enabled: Boolean(id),
  });
  const readiness = usePaperReadiness(id ? runsQuery.data : []);
  const mine = (deploymentsQuery.data ?? []).filter((d) => d.ir_id?.trim() === id);
  const lapses = mine.filter((d) => d.holds_slot).map(failingVersionCheck).filter((check): check is VersionCheck => check !== null);
  // Nothing is asked without an id: an unsaved strategy has no deployment.
  const deployments: DeploymentsKnown = !id
    ? "read"
    : deploymentsQuery.isError
      ? "failed"
      : deploymentsQuery.data === undefined
        ? "loading"
        : deploymentsQuery.data.length < DEPLOYMENTS_READ
          ? "read"
          : "partial";
  const stages = stagesFor({
    saved: saved && Boolean(id),
    runs: id ? runsQuery.data : [],
    readiness,
    paperRunning: mine.filter((d) => d.holds_slot).length,
    paperEver: mine.length,
    deployments,
    runsFailed: runsQuery.isError,
    paperLapse: lapses[0] ?? null,
    shownRun: paper && { approved: paper.verdict.kind === "can_deploy", page: current === "paper" ? "deploy" : "runPage" },
  });
  // The run page's own run is a finished backtest, whatever the strategy's run list says yet.
  const backtestsStage = stages[1]!;
  if (paper && backtestsStage.status !== "reached") Object.assign(backtestsStage, { status: "reached", state: "This run" });
  const paperStage = stages[2]!;
  if (paper && paperStage.status !== "reached") paperStage.state = VERDICT_STATE[paper.verdict.kind];
  const holding = lastReached(stages);
  // On the run page the run's own verdict is the next step: said once, here (#929 review 2). The
  // gate's failing checks' steps are said whatever stage the strategy reached (#963 review).
  // A null next is said elsewhere on the page, so no Next line repeats it (#999).
  const next = paper?.next !== undefined
    ? paper.next
    : paper && holding.id === "backtests" && paper.verdict.kind !== "can_deploy"
      ? paper.verdict.text
      : holding.gate;

  return (
    <nav aria-label="Strategy stages" data-testid="stage-bar" className="space-y-1 text-[11px]">
      {/* One row; below 768px it scrolls, with a fade at the edge (#929 review 2). From 768px up a chip
          that doesn't fit goes to a second line, so a narrow column, such as 1024px with Learn open, never widens the page. */}
      {/* relative: the chips' sr-only words stay inside the clip, so a phone page doesn't widen (#929 review). */}
      <ol className="relative flex min-w-0 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden [mask-image:linear-gradient(to_right,black_85%,transparent)] md:flex-wrap md:overflow-visible md:[mask-image:none]">
        {stages.map((stage, i) => (
          <li key={stage.id} className="flex shrink-0 items-center gap-1">
            {i > 0 ? <span aria-hidden className="text-ink-faint">›</span> : null}
            <Popover>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  data-testid={`stage-${stage.id}`}
                  data-status={stage.status}
                  aria-current={stage.id === current ? "step" : undefined}
                  className={
                    "whitespace-nowrap rounded-full border px-2 py-0.5 text-ink hover:bg-surface-raised focus:outline-none focus:ring-1 focus:ring-accent " +
                    (stage.id === current ? "border-accent bg-surface-raised font-semibold" : "border-line bg-surface")
                  }
                >
                  <span aria-hidden className={stage.status === "reached" ? "text-accent" : "text-ink-faint"}>{MARK[stage.status]} </span>
                  {i + 1} {stage.title} · <span data-testid={`stage-${stage.id}-state`}>{stage.state}</span>
                  <span className="sr-only"> ({STATUS_WORDS[stage.status]})</span>
                </button>
              </PopoverTrigger>
              <PopoverContent align="start" className="w-72 space-y-1 p-3 text-[12px]" data-testid={`stage-${stage.id}-details`}>
                <p className="font-semibold text-ink">
                  {i + 1}. {stage.title}: {stage.state}
                </p>
                <p className="text-ink-muted">
                  <span className="font-medium text-ink">Got here by:</span> {stage.reachedBy}
                </p>
                {stage.gate ? (
                  <p className="text-ink-muted">
                    <span className="font-medium text-ink">To go on:</span> {stage.gate}
                  </p>
                ) : null}
                {stage.id === "backtests" && runsHref ? (
                  <Link data-testid="stage-backtests-runs" to={runsHref} className="inline-block pt-1 font-medium text-accent underline">
                    See this strategy's runs
                  </Link>
                ) : null}
              </PopoverContent>
            </Popover>
          </li>
        ))}
      </ol>
      {next || paper?.action ? (
        <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
          {next ? (
            <p data-testid="stage-next" className="text-ink-muted">
              <span className="font-medium text-ink">Next:</span> {next}
            </p>
          ) : (
            <span />
          )}
          {paper?.action}
        </div>
      ) : null}
    </nav>
  );
}
