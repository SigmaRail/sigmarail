import { useQuery } from "@tanstack/react-query";
import { fetchBacktestRuns } from "../api/backtests";
import { fetchPaperDeployments, holdsSlot } from "../api/paperDeployments";
import { usePaperReadiness, type PaperReadiness } from "../lib/paperReadiness";
import type { BacktestRunSummary } from "../types";

export type StageId = "strategy" | "backtests" | "paper" | "live";

export type Stage = {
  id: StageId;
  title: string;
  /** Where the strategy is in this stage, said plainly. */
  state: string;
  /** How a strategy gets into this stage, and who does it. */
  reachedBy: string;
  /** What lets the strategy into the next stage, and who decides; null for the last stage. */
  gate: string | null;
  /** reached: the strategy is in or past this stage; open: it may enter; closed: not yet. */
  status: "reached" | "open" | "closed";
};

/**
 * The four stages of one strategy (#929): Strategy → Backtests → Paper → Live, each with its state,
 * its gate and who can pass it. A person promotes a strategy to paper; an agent can only stop it.
 */
export function stagesFor({
  saved,
  runs,
  readiness,
  paperRunning,
  paperEver,
}: {
  saved: boolean;
  runs: BacktestRunSummary[] | undefined;
  readiness: PaperReadiness;
  paperRunning: number;
  paperEver: number;
}): Stage[] {
  const finished = (runs ?? []).filter((run) => run.status === "done").length;
  const approved = readiness.kind === "open" && finished > 0;
  return [
    {
      id: "strategy",
      title: "Strategy",
      state: saved ? "Written and saved" : "Not saved yet",
      reachedBy: "You or an agent writes and saves it.",
      gate: "Run a backtest of it.",
      status: "reached",
    },
    {
      id: "backtests",
      title: "Backtests",
      state: runs === undefined ? "Checking…" : finished === 0 ? "No finished runs yet" : `${finished} finished run${finished === 1 ? "" : "s"}`,
      reachedBy: "You or an agent runs a backtest of the saved strategy.",
      gate: "Risk signs off this version's limits and the Validator doesn't reject it; then a new run. Risk and the Validator decide.",
      status: finished > 0 ? "reached" : saved ? "open" : "closed",
    },
    {
      id: "paper",
      title: "Paper",
      state:
        paperRunning > 0
          ? `Running on paper${paperRunning > 1 ? ` (${paperRunning})` : ""}`
          : paperEver > 0
            ? "Stopped"
            : finished === 0
              ? "Not deployed"
              : readiness.kind === "checking"
                ? "Checking approval…"
                : readiness.kind === "unknown"
                  ? "Approval couldn't be checked"
                  : approved
                    ? "Approved; not deployed"
                    : "Not approved yet",
      reachedBy: "A person starts a deployment of an approved run. Anyone, agents too, can stop it.",
      gate: "Live trading isn't built yet.",
      status: paperEver > 0 ? "reached" : approved ? "open" : "closed",
    },
    {
      id: "live",
      title: "Live",
      state: "Not built yet",
      reachedBy: "Not built yet.",
      gate: null,
      status: "closed",
    },
  ];
}

const DOT: Record<Stage["status"], string> = {
  reached: "bg-accent",
  open: "border border-accent bg-transparent",
  closed: "border border-line bg-transparent",
};

const STATUS_WORDS: Record<Stage["status"], string> = { reached: "reached", open: "open to it", closed: "not yet" };

/** One stage bar for a strategy, on the editor, run and Deploy pages (#929). */
export function StageBar({ irId, saved = true, current }: { irId: string | null | undefined; saved?: boolean; current: StageId }) {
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
  const stages = stagesFor({
    saved: saved && Boolean(id),
    runs: id ? runsQuery.data : [],
    readiness,
    paperRunning: mine.filter(holdsSlot).length,
    paperEver: mine.length,
  });
  // A grid, not a scrolling row: four across when there is room, two by two on a narrow screen or
  // beside the Learn sidecar, so every stage shows whole (#929 review 3).
  return (
    <nav aria-label="Strategy stages" data-testid="stage-bar">
      <ol className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,13rem),1fr))] gap-1.5 text-[11px]">
        {stages.map((stage, i) => (
          <li
            key={stage.id}
            data-testid={`stage-${stage.id}`}
            data-status={stage.status}
            aria-current={stage.id === current ? "step" : undefined}
            className={"min-w-0 rounded border px-2 py-1 " + (stage.id === current ? "border-accent bg-surface-raised" : "border-line bg-surface")}
          >
            <div className="flex items-center gap-1.5 font-semibold text-ink">
              <span aria-hidden className={`inline-block h-2 w-2 shrink-0 rounded-full ${DOT[stage.status]}`} />
              <span>
                {i + 1}. {stage.title}
              </span>
              <span className="sr-only">({STATUS_WORDS[stage.status]})</span>
            </div>
            <div className="text-ink" data-testid={`stage-${stage.id}-state`}>{stage.state}</div>
            {stage.id !== "live" ? (
              <div className="text-ink-muted" data-testid={`stage-${stage.id}-reached-by`}>
                <span className="font-medium">Got here by:</span> {stage.reachedBy}
              </div>
            ) : null}
            {stage.gate ? (
              <div className="text-ink-muted" data-testid={`stage-${stage.id}-gate`}>
                <span className="font-medium">To go on:</span> {stage.gate}
              </div>
            ) : null}
          </li>
        ))}
      </ol>
    </nav>
  );
}
