/**
 * The trial edit's answer, as the strategy change panel reads it (ADR 0144; the shape agreed on
 * the trial edit's issue). The panel only places these values: it never works one out.
 *
 * Without `operation_indexes` the panel can't tell which operations make a change, so every line
 * then shares one checkbox.
 */

export type EditOperation = { op: string; [key: string]: unknown };

/**
 * One served line of description. A rule's entry has a line whose path is the rule's own item; an
 * added rule's entry may have a second, whose path is the slot's rule order.
 */
export type Described = { path: string; before?: string | null; after?: string | null };

export type TrialChange = {
  item: string;
  change: "added" | "removed" | "changed" | "moved";
  before?: unknown;
  after?: unknown;
  described?: Described[] | null;
  /** Positions, in the operations the trial was sent, of the operations that make this change. */
  operation_indexes?: number[];
  /** The part's name as served: a rule's label or else its ID, a param's or def's name, the Spec's title for any other part. */
  title?: string | null;
  /** The served unit text for the part's value; null when it has none. */
  unit?: string | null;
  /** How to read the value: `percent_of_equity` reads a stored 0.08 as 8. Null when it has none. */
  display?: string | null;
};

export type Diagnostic = { code: string; path?: string; message: string; rule_id?: string };
/** `text` is written for a requirement that isn't met; the panel shows only how many are not met. */
export type Requirement = { id: string; met: boolean; paths?: string[]; text?: string };

/** A side's checks. A missing key was not checked, which is not the same as passing. */
export type Checks = {
  runnable?: boolean | null;
  diagnostics?: Diagnostic[] | null;
  requirements?: Requirement[] | null;
};

export type TrialOk = {
  ok: true;
  saved: false;
  /** The strategy's name before the change. An empty name is served as empty. */
  name?: string;
  /** Null when the trial ran on a document that was never saved. */
  base_hash: string | null;
  after_hash: string;
  operations: EditOperation[];
  changes: TrialChange[];
  checks_before?: Checks | null;
  checks_after?: Checks | null;
};

/** A refusal from the trial or from the edit, with the server's own message. */
export type Refusal = {
  ok: false;
  code: string;
  message: string;
  currentHash?: string;
  /** For `invalid_edit`: the position of the refused operation in the operations sent. */
  index?: number;
  reason?: string;
};

export type EditOk = { ok: true; irContentHash?: string; [key: string]: unknown };

export function isRefusal(value: unknown): value is Refusal {
  return typeof value === "object" && value !== null && (value as { ok?: unknown }).ok === false;
}

export function isTrialOk(value: unknown): value is TrialOk {
  const answer = value as Partial<TrialOk> | null;
  // Save sends the trial's `base_hash` and reads a lost save by its `after_hash`: an answer without both is no trial.
  return (
    typeof answer === "object" && answer !== null && answer.ok === true && Array.isArray(answer.changes) &&
    (answer.base_hash === null || typeof answer.base_hash === "string") && typeof answer.after_hash === "string"
  );
}

/** A value's one plain number or text, whether given bare or as a literal expression; else undefined. */
export function plainValue(value: unknown): number | string | undefined {
  const inner = (value as { type?: unknown } | null)?.type === "lit" ? (value as { value?: unknown }).value : value;
  return typeof inner === "number" || typeof inner === "string" ? inner : undefined;
}

/** `plain` in the form `value` had it: bare, or as a literal expression. */
export function inFormOf(value: unknown, plain: number | string): unknown {
  return typeof value === "object" && value !== null ? { ...value, value: plain } : plain;
}

export const PERCENT_OF_EQUITY = "percent_of_equity";

/** A stored fraction as its percent number, as Studio reads this display: 0.085 is 8.5. */
export const asPercent = (fraction: number) => Math.round(fraction * 10000) / 100;
