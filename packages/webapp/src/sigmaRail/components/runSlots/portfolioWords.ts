import { plainCode } from "../../lib/servedTitle";

/**
 * Portfolio allocation decisions and limits in words (#536).
 *
 * The run records each decision's reason as the allocator wrote it (`src/sigmarail_lab/v3/
 * allocation.py`), with limit names and weights as fractions: "max_positions 5 reached",
 * "needs 0.25, room 0.1 (overflow=skip)". These read them back as sentences with percentages.
 * A reason in no known form is shown as recorded, with underscores as spaces.
 */

/** A Portfolio decision's outcome as the Portfolio tab names it. */
export const OUTCOME_WORDS = { taken: "Taken", held: "Held", scaled: "Scaled", skipped: "Skipped", exited: "Exited" } as const;

const NUM = String.raw`(-?[\d.]+(?:e[-+]?\d+)?)`;

/** A weight as a percentage: 0.98 → "98%", 0.125 → "12.5%". */
export function weightPct(value: number | string): string {
  const v = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(v)) return String(value);
  // To 0.01%: a skip at the edge of a limit must not read "needed 20% with only 20% left".
  return `${parseFloat((v * 100).toFixed(2))}%`;
}

const words = (name: string) => plainCode(name);
/** A recorded group value (`'Technology'`, `"Energy"`) without its Python quotes. */
const groupValue = (value: string) => value.replace(/^['"]|['"]$/g, "");

type Rule = [RegExp, (...m: string[]) => string];

const RULES: Rule[] = [
  [/^fits all limits$/, () => "fits within every limit"],
  [/^held; no rule changed it$/, () => "held; no rule changed it"],
  [/^max_positions (\d+) reached$/, (n) => `the strategy already holds its limit of ${n} positions`],
  [
    new RegExp(`^needs ${NUM}, room ${NUM} \\(overflow=skip\\)$`),
    (need, room) => `needed ${weightPct(need)} with only ${weightPct(room)} of room left, so it and every later candidate were skipped`,
  ],
  [/^an earlier candidate overflowed \(overflow=skip\)$/, () => "an earlier candidate did not fit, so later candidates were skipped"],
  [new RegExp(`^capped to max_weight ${NUM}$`), (w) => `capped at the ${weightPct(w)} limit per position`],
  [
    new RegExp(`^scaled by ${NUM} to fit room ${NUM}$`),
    (f, room) => `scaled to ${weightPct(f)} of its target so the new entries fit the ${weightPct(room)} of room left`,
  ],
  [
    new RegExp(`^increase from ${NUM} to ${NUM} reduced to the room left ${NUM} under max_exposure and cash_buffer$`),
    (from, to, room) =>
      `increase from ${weightPct(from)} to ${weightPct(to)} cut to the ${weightPct(room)} left under the exposure limit and cash buffer`,
  ],
  [
    new RegExp(`^increase from ${NUM} to ${NUM} reduced to the room left ${NUM} in (\\w+) (.+) under its max_weight ${NUM}$`),
    (from, to, room, by, value, max) =>
      `increase from ${weightPct(from)} to ${weightPct(to)} cut to the ${weightPct(room)} left in ${words(by)} ${groupValue(value)}, ` +
      `which allows ${weightPct(max)} in all`,
  ],
  [/^a Portfolio rule raised the target; fits all limits$/, () => "a Portfolio rule raised the target; it fits within every limit"],
  [
    new RegExp(`^a Portfolio rule raised the target; capped to max_weight ${NUM}$`),
    (w) => `a Portfolio rule raised the target; capped at the ${weightPct(w)} limit per position`,
  ],
  // The allocator's own sentences, shown as it recorded them: they are reasons, not names to look up.
  [/^a Portfolio rule exited the holding$/, () => "a Portfolio rule exited the holding"],
  [/^a Portfolio rule set a new target$/, () => "a Portfolio rule set a new target"],
  [
    new RegExp(
      `^a Portfolio rule raised the target to ${NUM}; held at ${NUM}, already at or above max_weight ${NUM}, so it keeps its weight$`,
    ),
    (to, held, max) =>
      `a Portfolio rule raised the target to ${weightPct(to)}; held at ${weightPct(held)}, already at or above the ` +
      `${weightPct(max)} limit per position, so it keeps its weight`,
  ],
  [
    /^(\w+) (.+) holds (\d+) of max_positions (\d+)$/,
    (by, value, held, max) => `${words(by)} ${groupValue(value)} already holds ${held} of the ${max} positions it allows`,
  ],
  [
    new RegExp(`^needs ${NUM}, room ${NUM} in (\\w+) (.+) under its max_weight ${NUM} \\(overflow=(\\w+)\\)$`),
    (need, room, by, value, max) =>
      `needed ${weightPct(need)} with only ${weightPct(room)} left in ${words(by)} ${groupValue(value)}, which allows ${weightPct(max)} in all`,
  ],
  [
    new RegExp(`^clipped to the room left ${NUM} in (\\w+) (.+) under its max_weight ${NUM} \\(overflow=clip\\)$`),
    (room, by, value, max) => `cut to the ${weightPct(room)} left in ${words(by)} ${groupValue(value)}, which allows ${weightPct(max)} in all`,
  ],
];

/** A recorded decision reason as a sentence. */
export function reasonWords(reason: string): string {
  const text = reason.trim();
  for (const [pattern, say] of RULES) {
    const m = pattern.exec(text);
    if (m) return say(...m.slice(1));
  }
  return words(text);
}

/** The session's allocation limits as phrases: "at most 5 positions", "cash buffer 2%". */
export function limitWords(limits: Record<string, unknown> | null | undefined): string[] {
  if (!limits) return [];
  const out: string[] = [];
  const num = (key: string) => (typeof limits[key] === "number" ? (limits[key] as number) : null);
  const positions = num("max_positions");
  if (positions != null) out.push(`at most ${positions} ${positions === 1 ? "position" : "positions"}`);
  const maxWeight = num("max_weight");
  if (maxWeight != null) out.push(`at most ${weightPct(maxWeight)} in one position`);
  const exposure = num("max_exposure");
  if (exposure != null) out.push(`invested at most ${weightPct(exposure)}`);
  const buffer = num("cash_buffer");
  if (buffer != null) out.push(`cash kept back ${weightPct(buffer)}`);
  const room = num("room");
  if (room != null) out.push(`so at most ${weightPct(room)} can be invested`);
  const groups = Array.isArray(limits.groups) ? (limits.groups as Array<Record<string, unknown>>) : [];
  for (const g of groups) {
    const by = words(String(g.by ?? "group"));
    const parts = [
      typeof g.max_positions === "number" ? `${g.max_positions} ${g.max_positions === 1 ? "position" : "positions"}` : null,
      typeof g.max_weight === "number" ? weightPct(g.max_weight) : null,
    ].filter(Boolean);
    if (parts.length) out.push(`at most ${parts.join(" and ")} per ${by}`);
  }
  const known = new Set(["max_positions", "max_weight", "max_exposure", "cash_buffer", "room", "groups"]);
  for (const [key, value] of Object.entries(limits)) {
    if (!known.has(key) && value != null && typeof value !== "object") out.push(`${words(key)} ${String(value)}`);
  }
  return out;
}

const STATUS_WORDS: Record<string, string> = {
  kept: "kept",
  retargeted: "new target",
  increased: "increased",
  capped_room: "cut to the room left",
  capped_max_weight: "capped per position",
  scaled: "scaled to fit",
  clipped: "cut by a group limit",
};

/** A recorded decision status in words, for the ones the outcome alone doesn't say. */
export function statusWords(status: string): string {
  return STATUS_WORDS[status] ?? words(status);
}
