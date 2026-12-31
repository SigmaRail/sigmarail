import { formatDate } from "./format";

/** Every ISO date in a recorded reason, written as the page writes dates (#1003). */
function withDates(text: string): string {
  return text.replace(/\b\d{4}-\d{2}-\d{2}\b/g, (iso) => formatDate(iso));
}

/** Whether a paper decision was skipped for starting too late; the engine's reason and its alert share these words (#1579). */
export function startedTooLate(text: string): boolean {
  return /must start before 09:25 ET/.test(text);
}

/** Whether no paper decision ran because the engine wasn't running at the decision's time (#1580). */
export function engineWasDown(text: string): boolean {
  return /engine wasn't running at 09:00 ET/.test(text);
}

/** Whether a deployment's first start came after that day's decision time (#1580). */
export function firstStartedAfter(text: string): boolean {
  return /deployment started after 09:00 ET/.test(text);
}

/** Whether the engine stopped during a paper decision, which isn't made again (#1580). */
export function stoppedWhileDeciding(text: string): boolean {
  return /stopped while the strategy was deciding/.test(text);
}

/** Whether no paper decision was made because a stop and sell was waiting (#1582). */
export function saleWasWaiting(text: string): boolean {
  return /a stop and sell was waiting/.test(text);
}

function paperWords(text: string): string {
  if (saleWasWaiting(text)) return "a stop and sell was waiting, so the strategy made no decision";
  if (stoppedWhileDeciding(text)) return "the engine stopped while the strategy was deciding";
  if (engineWasDown(text)) return "the engine wasn't running at 09:00 ET, when the decision is made, or couldn't begin the decision";
  if (firstStartedAfter(text)) return "the strategy was deployed after 09:00 ET, when the day's decision is made";
  if (startedTooLate(text)) return "the decision didn't start before 09:25 ET, the limit for trading at the open";
  if (/list of stock splits couldn't be read/.test(text)) return "that morning's list of stock splits couldn't be read";
  // A paper session reads its day's members file; the runtime writes file names and paths.
  if (/data not loaded/.test(text)) return "that day's market data hadn't loaded";
  if (/has \d+ lines for/.test(text)) return "that day's data file was listed twice";
  if (/missing|has no line/.test(text)) return "that day's members file was missing";
  if (/sha256|hash/i.test(text)) return "that day's members file didn't match its checksum";
  return text ? "that day's members file couldn't be used" : "no reason was recorded";
}

function backtestWords(text: string): string {
  if (!text) return "reason not recorded";
  // The runtime's words for a data date with no captured universe rows (#871).
  const noUniverse = /^no captured universe for (\S+)$/.exec(text);
  if (noUniverse) {
    return `the run had no universe rows for ${formatDate(noUniverse[1]!)}, so there was nothing to choose from. This usually means that day's data wasn't loaded when the run was set up; a run ending a day earlier avoids it`;
  }
  // No bar at all for the data date (sigmarail_lab.v3.lean_algorithm): say it without the engine's words.
  const notLoaded = /^no completed (\d{4}-\d{2}-\d{2}) bar for any symbol: data not loaded$/.exec(text);
  if (notLoaded) return `no prices loaded for ${formatDate(notLoaded[1]!)}`;
  return withDates(text);
}

/**
 * A skipped session's recorded reason in plain words (#566, #871, #883, #1003). A backtest keeps any
 * other reason as recorded; a paper session's other reasons are about its members file, the morning's list of splits, or a decision that was missed or started too late.
 */
export function skipReasonWords(reason: string | null | undefined, run: "paper" | "backtest"): string {
  const text = (reason ?? "").trim();
  return run === "paper" ? paperWords(text) : backtestWords(text);
}
