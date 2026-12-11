import { Popover, PopoverContent, PopoverTrigger } from "@sb/webapp-core/components/ui/popover";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { fetchBacktestRuns } from "../api/backtests";
import {
  failingVersionCheck,
  fetchPaperDeployments,
  holdsSlot,
  VERSION_CHECK_CHIP,
  versionCheckWords,
  type VersionCheckCode,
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

const BACKTESTS_GATE = "Risk signs off this version's limits and the Validator accepts it; then run it again. Risk and the Validator decide.";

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
  paperLapse = null,
}: {
  saved: boolean;
  runs: BacktestRunSummary[] | undefined;
  readiness: PaperReadiness;
  paperRunning: number;
  paperEver: number;
  /** What changed on a running deployment's version since it started (#942), or null. */
  paperLapse?: VersionCheckCode | null;
}): Stage[] {
  const done = (runs ?? []).filter((run) => run.status === "done");
  const finished = done.length;
  // Paper trades at the open only: runs at the close are never checked, so they never approve (#929 review 1).
  const atOpen = done.filter((run) => run.schedule?.decide !== "at_close").length;
  const onlyAtClose = finished > 0 && atOpen === 0;
  const approved = readiness.kind === "open" && atOpen > 0;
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
      gate: onlyAtClose ? AT_CLOSE : BACKTESTS_GATE,
      status: finished > 0 ? "reached" : saved ? "open" : "closed",
    },
    {
      id: "paper",
      title: "Paper",
      state:
        paperRunning > 0
          ? `Running${paperRunning > 1 ? ` (${paperRunning})` : ""}${paperLapse ? `, ${VERSION_CHECK_CHIP[paperLapse]}` : ""}`
          : paperEver > 0
            ? "Stopped"
            : finished === 0
              ? "Not deployed"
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
      gate: paperRunning > 0 && paperLapse ? versionCheckWords(paperLapse) : "Live trading isn't built yet.",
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

/**
 * The step that gets a refused run to paper, said as what happens next (#929 review): the chip
 * already says it isn't available. Codes not listed keep the verdict's own sentence.
 */
export const NEXT_FOR_CODE: Record<string, string> = {
  risk_sign_off_missing: "Risk signs off this version's limits, then run it again.",
  risk_sign_off_withdrawn: "Risk signs off this version's limits again, then run it again.",
  validator_rejected: "The Validator rejected this version; only the owner's override lets it through.",
  validator_accept_missing: "The Validator accepts this version.",
  costs_not_stated: "Run it again with its trading costs stated.",
};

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
  paper?: { verdict: DeployVerdict; action?: ReactNode; next?: string };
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
    queryFn: () => fetchPaperDeployments(50),
    enabled: Boolean(id),
  });
  const readiness = usePaperReadiness(id ? runsQuery.data : []);
  const mine = (deploymentsQuery.data ?? []).filter((d) => d.ir_id?.trim() === id);
  const lapses = mine.filter(holdsSlot).map(failingVersionCheck).filter((code): code is VersionCheckCode => code !== null);
  const stages = stagesFor({
    saved: saved && Boolean(id),
    runs: id ? runsQuery.data : [],
    readiness,
    paperRunning: mine.filter(holdsSlot).length,
    paperEver: mine.length,
    paperLapse: lapses[0] ?? null,
  });
  // The run page's own run is a finished backtest, whatever the strategy's run list says yet.
  const backtestsStage = stages[1]!;
  if (paper && backtestsStage.status !== "reached") Object.assign(backtestsStage, { status: "reached", state: "This run" });
  const paperStage = stages[2]!;
  if (paper && paperStage.status !== "reached") paperStage.state = VERDICT_STATE[paper.verdict.kind];
  const holding = lastReached(stages);
  // On the run page the run's own verdict is the next step: said once, here (#929 review 2).
  const next = paper && holding.id === "backtests" && paper.verdict.kind !== "can_deploy" ? (paper.next ?? paper.verdict.text) : holding.gate;

  return (
    <nav aria-label="Strategy stages" data-testid="stage-bar" className="space-y-1 text-[11px]">
      {/* One row; below 768px it scrolls, with a fade at the edge (#929 review 2). */}
      {/* relative: the chips' sr-only words stay inside the clip, so a phone page doesn't widen (#929 review). */}
      <ol className="relative flex items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden [mask-image:linear-gradient(to_right,black_85%,transparent)] md:overflow-visible md:[mask-image:none]">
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
