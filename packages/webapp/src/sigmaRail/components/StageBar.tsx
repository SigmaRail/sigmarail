import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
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
  /** What lets the strategy into the next stage. */
  gate: string;
  /** Who can pass that gate. */
  who: string;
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
      gate: "Save it, then run a backtest.",
      who: "You or an agent.",
      status: "reached",
    },
    {
      id: "backtests",
      title: "Backtests",
      state: runs === undefined ? "Checking…" : finished === 0 ? "No finished runs yet" : `${finished} finished run${finished === 1 ? "" : "s"}`,
      gate: "Risk signs off this version's limits, the Validator doesn't reject it, and a run started after the sign-off.",
      who: "Risk and the Validator decide; a person deploys.",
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
      gate: "Live trading isn't built yet.",
      who: "Only a person starts a deployment; anyone, agents too, can stop it.",
      status: paperEver > 0 ? "reached" : approved ? "open" : "closed",
    },
    {
      id: "live",
      title: "Live",
      state: "Not built yet",
      gate: "—",
      who: "—",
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
  return (
    <nav aria-label="Strategy stages" data-testid="stage-bar" className="overflow-x-auto">
      <ol className="flex min-w-max items-stretch gap-1 text-[11px]">
        {stages.map((stage, i) => (
          <li key={stage.id} className="flex items-stretch gap-1">
            {i > 0 ? <ChevronRight aria-hidden className="mt-1 h-3.5 w-3.5 shrink-0 text-ink-faint" /> : null}
            <div
              data-testid={`stage-${stage.id}`}
              data-status={stage.status}
              aria-current={stage.id === current ? "step" : undefined}
              title={stage.gate === "—" ? undefined : `To go on: ${stage.gate} ${stage.who}`}
              className={
                "max-w-[15rem] rounded border px-2 py-1 " +
                (stage.id === current ? "border-accent bg-surface-raised" : "border-line bg-surface")
              }
            >
              <div className="flex items-center gap-1.5 font-semibold text-ink">
                <span aria-hidden className={`inline-block h-2 w-2 rounded-full ${DOT[stage.status]}`} />
                {stage.title}
                <span className="sr-only">({STATUS_WORDS[stage.status]})</span>
              </div>
              <div className="text-ink" data-testid={`stage-${stage.id}-state`}>{stage.state}</div>
              {stage.gate !== "—" ? (
                <div className="text-ink-muted">
                  <span className="font-medium">To go on:</span> {stage.gate} <span className="italic">{stage.who}</span>
                </div>
              ) : null}
            </div>
          </li>
        ))}
      </ol>
    </nav>
  );
}
