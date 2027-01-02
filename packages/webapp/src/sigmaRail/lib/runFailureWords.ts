/**
 * A failed run's error in words (#567): one sentence on what failed and what to do next, with
 * the recorded error kept for a Details control, minus local file paths. The sentence is chosen
 * from the error's recorded text; an error it doesn't recognise says only that the run stopped
 * with an error. The cause in words belongs to the backend (#445); this names the known kinds.
 */
export type FailureWords = { sentence: string; next: string; details: string | null };

const OUT_OF_MEMORY = {
  sentence: "The backtest ran out of memory and was stopped.",
  next: "Shorten the date range or narrow the universe, then run it again.",
};

// In the order the backend reads them (`failure_reason`): a memory kill or a full disk is the
// cause even when saving the results is what met it. ClickHouse's own full disk is not the run's.
const KINDS: Array<{ test: RegExp; sentence: string | ((m: RegExpMatchArray) => string); next: string }> = [
  { test: /^Cancell?ed by user/i, sentence: "This run was cancelled.", next: "Run it again when you're ready." },
  {
    test: /worker restarted while this job was running/i,
    sentence: "The backtest worker restarted while this run was in progress, so it was stopped.",
    next: "Submit the backtest again.",
  },
  {
    test: /^Queued .*is missing its/i,
    sentence: "The run was queued without its strategy, date range or run settings.",
    next: "Submit it again from the strategy.",
  },
  {
    test: /^This backtest didn't start because LEAN's market hours file or symbol file is missing\./,
    sentence: "This backtest didn't start because LEAN's market hours file or symbol file is missing.",
    next: "Restart the backtest worker, then run the backtest again.",
  },
  { test: /killed for memory \(OOMKilled|reported an out-of-memory kill/i, ...OUT_OF_MEMORY },
  {
    test: /^(?![\s\S]*(?:Received ClickHouse|ClickHouse(?:DataProvider|Error|Exception)|clickhouse_connect))[\s\S]*No space left on device/i,
    sentence: "The backtest ran out of disk space and stopped.",
    next: "Free disk space where backtests run, shorten the date range or narrow the universe, then run it again.",
  },
  {
    test: /^Backtest result persistence failed/i,
    sentence: "The backtest finished, but its results could not be saved.",
    next: "Run it again. If it fails the same way, open the execution log and keep the run ID from Details: they say where saving stopped.",
  },
  { test: /OOMKilled|out of memory|rc=137\b/i, ...OUT_OF_MEMORY },
  {
    // A data file, the list of them or an answer, missing or changed when the run read it (ADR 0159).
    test: /^lean exited rc=-?\d+: (?:[\s\S]*No such file or directory: '[^']*\/capture\/(?:index\.jsonl|failed\.json|request-\d+(?:\.answer)?\.json|(?:request-\d+\/)?\d{4}-\d{2}-\d{2}\.json)'|capture\/(?:index\.jsonl|failed\.json|request-\d+(?:\.answer)?\.json|(?:request-\d+\/)?\d{4}-\d{2}-\d{2}\.json) )/i,
    sentence: "The backtest stopped because its data files were missing or did not match what was prepared.",
    next: "Run it again.",
  },
  {
    // LEAN's price source could not read prices, or their splits and dividends (ADR 0159 rule 9).
    test: /could not read the (?:prices|splits and dividends), so this backtest was stopped/,
    sentence: "The data service failed while the backtest ran.",
    next: "Run it again in a few minutes.",
  },
  {
    // The engine's own refusal of a record larger than SigmaRail stores, shown as written.
    test: /This backtest was stopped after [\d,]+ of its [\d,]+ sessions because its session record would reach about [\d,]+ MB, and SigmaRail stores up to [\d,]+ MB\./,
    sentence: (m) => m[0],
    next: "Shorten the date range or narrow the universe, then run it again.",
  },
  {
    test: /Traceback \(most recent call last\)|\bRuntime Error\b|Exception:/,
    sentence: "The strategy stopped with an error while the backtest ran.",
    next: "Open the execution log to see where, fix the strategy, and run it again.",
  },
  {
    test: /lean exited rc=(\d+)/i,
    sentence: (m) => `The backtest engine stopped with an error (exit code ${m[1]}).`,
    next: "Open the execution log to see the error, then run it again.",
  },
];

// An absolute path: optional `~` or drive letter, a separator, then at least one folder. Only a
// user folder (after Users/ or home/) may hold spaces; other parts stop at a space, quote or
// colon. The lookbehinds keep words like "and/or" and URLs ("https://…") untouched, while a path
// after a colon (a Docker mount "a:/b", a PATH list) is still caught.
const PART = `[^\\s"'()<>,:\\\\/]+`;
const SEP = `[\\\\/]`;
const LOCAL_PATH = new RegExp(
  `(?<![\\w/.\\\\~])(?<!:(?=//))(?:~|[A-Za-z]:)?${SEP}` +
    `(?:(?:Users|home)${SEP}${PART}(?: ${PART})*${SEP}(?:${PART}${SEP})*|(?:${PART}${SEP})+)` +
    `(?:${PART})?`,
  "gi",
);
// A bare user folder ("/Users/bob", "C:\\Users\\bob"): its last part is the user's name.
const BARE_HOME = /^(?:~|[A-Za-z]:)?[\\/](?:Users|home)[\\/][^\\/]*[\\/]?$/i;

/** Local file paths in an error, cut to their file name: no user or machine folders shown. */
export function withoutLocalPaths(text: string): string {
  return text.replace(LOCAL_PATH, (path) => {
    if (BARE_HOME.test(path)) return "…/";
    const name = path.split(/[\\/]/).pop();
    return name ? `…/${name}` : "…/";
  });
}

export function failureWords(error: string | null | undefined): FailureWords {
  const raw = (error ?? "").trim();
  const details = raw ? withoutLocalPaths(raw) : null;
  for (const kind of KINDS) {
    const m = raw.match(kind.test);
    if (m) return { sentence: typeof kind.sentence === "string" ? kind.sentence : kind.sentence(m), next: kind.next, details };
  }
  return raw
    ? { sentence: "The run stopped with an error.", next: "See the details below or open the execution log.", details }
    : { sentence: "The run stopped with an error, and no error message was recorded.", next: "Open the execution log.", details: null };
}

/**
 * The run the Backtests list opens on (#567): the newest finished run, never a failed or running
 * one; none when no run has finished. `runs` are newest first, as the list shows them.
 */
export function defaultRunId<T extends { run_id: string; status?: string | null }>(runs: T[]): string | null {
  return runs.find((r) => r.status === "done")?.run_id ?? null;
}
