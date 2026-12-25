/**
 * The strategy change panel's states and transitions (ADR 0144), with no view and no chat app.
 *
 * `step` takes a state and an event and returns the next state. A state with `pending` set asks
 * for one tool call; the view makes it and feeds the result back as an event carrying the same
 * `seq`, so a late answer to an older call is dropped.
 *
 * The panel works out no dependency between operations and fills in no value: it leaves out what
 * the person unticked, sends the rest, and shows what the server answers.
 */
import { EDIT_TOOL, TRIAL_TOOL, type PanelReport, type PanelTool, type ToolAnswer } from "./panelHost";
import {
  asPercent,
  inFormOf,
  isRefusal,
  isTrialOk,
  PERCENT_OF_EQUITY,
  plainValue,
  type Checks,
  type Diagnostic,
  type EditOperation,
  type TrialChange,
  type TrialOk,
} from "./trialAnswer";

/** What the panel is opened with: the assistant's proposal, as the trial's arguments. */
export type PanelRequest = {
  tenantContext: string;
  /** The saved strategy, or null when the proposal is tried on a document. */
  irId: string | null;
  expectedHash: string | null;
  document?: unknown;
  operations: EditOperation[];
};

/** Changes ticked together: those joined by a shared operation. Positions are in the proposal. */
export type Unit = { id: string; operations: number[] };
export type Line = { unit: string; change: TrialChange };

/** Why a trial was refused as a whole. `request` is a request error with no code, such as a permission. */
export type TrialRefusal = "firstTrial" | "noLongerFits" | "shared" | "legacy" | "notFound" | "other" | "request";

export type Problem =
  | { kind: "trialRefused"; why: TrialRefusal; message: string }
  | { kind: "trialNoAnswer" }
  /** The trial refused after an untick or an altered value; `operation` is the proposal's position to show it beside. */
  | { kind: "lineRefused"; operation: number; cause: "untick" | "alter"; message: string }
  | { kind: "conflict"; message: string }
  /** A request error with no code on Save, such as a permission. */
  | { kind: "saveNotAllowed"; message: string }
  | { kind: "saveRefused"; message: string }
  | { kind: "saveNoAnswer" };

/** The last trial that was answered: what Save would send, and what it would store. */
export type Tried = { sent: number[]; operations: EditOperation[]; answer: TrialOk };

export type Pending = { kind: "trial" | "save"; seq: number; tool: PanelTool; args: Record<string, unknown>; sent: number[] };

export type PanelState = {
  request: PanelRequest;
  /** The hash the next trial is sent with. */
  hash: string | null;
  /** The current hash a save's refusal gave, for "Try again on the new version". */
  newHash: string | null;
  units: Unit[] | null;
  lines: Line[];
  unticked: string[];
  /** The text the person put in a value's field, by the operation's position in the proposal. */
  altered: Record<number, string>;
  tried: Tried | null;
  /** `held`: a save got no answer, and the strategy was then found to hold exactly these changes. */
  phase: "loading" | "trying" | "ready" | "saving" | "saved" | "held" | "discarded";
  problem: Problem | null;
  /** The strategy changed after the changes were first shown, and they were tried again on it. */
  movedOn: boolean;
  /** A save got no answer, and the trial that follows reads what became of it. */
  afterLostSave: string | null;
  /** A save got no answer, and the trial after it answered: the save did not land. */
  saveDidNotLand: boolean;
  lastAction: "untick" | "alter" | "other";
  lastAltered: number | null;
  saved: { count: number; unticked: number; hash: string | null } | null;
  seq: number;
  pending: Pending | null;
};

export type PanelEvent =
  | { type: "toggle"; unit: string }
  | { type: "alter"; operation: number; text: string }
  | { type: "undo"; operation: number }
  | { type: "save" }
  | { type: "discard" }
  | { type: "tryAgain" }
  | { type: "answered"; seq: number; answer: ToolAnswer }
  | { type: "noAnswer"; seq: number };

// ── Reading the state ──────────────────────────────────────────────────────────────────────

const isTicked = (state: PanelState, unit: string) => !state.unticked.includes(unit);

/** The operation a line's value field alters: one operation, one change, one number or text. */
export function alterable(state: PanelState, line: Line): number | null {
  const indexes = unitOf(state, line.unit)?.operations ?? [];
  if (indexes.length !== 1 || state.lines.filter((l) => l.unit === line.unit).length !== 1) return null;
  if (line.change.change !== "changed") return null;
  return plainValue(state.request.operations[indexes[0]!]?.value) === undefined ? null : indexes[0]!;
}

/** Whether an operation's value is read and typed as a percent of equity: the answer says so, never the panel. */
export function readsAsPercent(state: PanelState, operation: number): boolean {
  const unit = state.units?.find((u) => u.operations.length === 1 && u.operations[0] === operation);
  const line = unit && state.lines.find((l) => l.unit === unit.id);
  return (
    line?.change.display === PERCENT_OF_EQUITY &&
    typeof plainValue(state.request.operations[operation]?.value) === "number"
  );
}

/** What a value's field holds for the proposed value: a percent of equity holds 8 for a stored 0.08. */
export function proposedText(state: PanelState, operation: number): string {
  const plain = plainValue(state.request.operations[operation]?.value);
  return String(typeof plain === "number" && readsAsPercent(state, operation) ? asPercent(plain) : plain);
}

const unitOf = (state: PanelState, id: string) => state.units?.find((unit) => unit.id === id);

/** The value an altered field stands for, or `undefined` when it holds nothing that can be sent. */
function alteredValue(proposed: unknown, text: string, percent: boolean): unknown {
  const typed = text.trim();
  if (typeof plainValue(proposed) !== "number") return typed === "" ? undefined : inFormOf(proposed, text);
  if (!DECIMAL.test(typed)) return undefined;
  // A percent moves its decimal point two places in the text, so 7 is sent as 0.07 and not 0.07000000000000001.
  return inFormOf(proposed, Number(percent ? `${typed}e-2` : typed));
}

const DECIMAL = /^[+-]?(\d+\.?\d*|\.\d+)$/;

/** Ticked operations whose field holds nothing to send: nothing is tried until each is filled. */
export function emptied(state: PanelState): number[] {
  return positionsToSend(state).filter(
    (i) => i in state.altered && sentValue(state, i) === undefined,
  );
}

const sentValue = (state: PanelState, i: number) =>
  alteredValue(state.request.operations[i]!.value, state.altered[i]!, readsAsPercent(state, i));

/**
 * The proposal's positions the next trial sends, in the proposal's order: every operation but
 * those of an unticked checkbox. An operation no change lists stays in.
 */
function positionsToSend(state: PanelState): number[] {
  const left = new Set(
    (state.units ?? []).filter((unit) => !isTicked(state, unit.id)).flatMap((unit) => unit.operations),
  );
  return state.request.operations.map((_, i) => i).filter((i) => !left.has(i));
}

function operationsFor(state: PanelState, positions: number[]): EditOperation[] {
  return positions.map((i) => {
    const operation = state.request.operations[i]!;
    return i in state.altered ? { ...operation, value: sentValue(state, i) } : operation;
  });
}

export const tickedLines = (state: PanelState) => state.lines.filter((line) => isTicked(state, line.unit)).length;

/** The name to show: the answer's, `""` when it is served empty, null when the answer has none. */
export const strategyName = (state: PanelState): string | null => state.tried?.answer.name ?? null;

/** Why Save is not offered at all, whatever is ticked. */
export function noSave(state: PanelState): "nothingChanged" | "neverSaved" | "nameUnknown" | null {
  if (!state.tried) return null;
  if (state.lines.length === 0) return "nothingChanged";
  if (state.tried.answer.base_hash === null || state.request.irId === null) return "neverSaved";
  return strategyName(state) === null ? "nameUnknown" : null;
}

export function canSave(state: PanelState): boolean {
  const blocking = state.problem && state.problem.kind !== "saveNotAllowed";
  return (
    state.phase === "ready" && !blocking && state.tried !== null && noSave(state) === null &&
    tickedLines(state) > 0 && state.tried.operations.length > 0 && emptied(state).length === 0
  );
}

export function report(state: PanelState): PanelReport {
  return {
    status:
      state.phase === "saved" ? "saved"
      : state.phase === "held" ? "holds_changes"
      : state.phase === "discarded" ? "discarded"
      : "not_saved",
    tickedOperations: state.phase === "discarded" || tickedLines(state) === 0 ? [] : (state.tried?.operations ?? []),
    proposedOperations: state.request.operations.length,
    savedHash: state.saved?.hash ?? null,
  };
}

// ── Checks ─────────────────────────────────────────────────────────────────────────────────

export type ProblemLists =
  /** Problems after the change, with those not reported before marked, then those gone. */
  | { kind: "marked"; after: { problem: Diagnostic; isNew: boolean }[]; gone: Diagnostic[] }
  /** The two lists as they are: a numbered position in a path makes matching unsafe. */
  | { kind: "sides"; before: Diagnostic[] | null; after: Diagnostic[] | null };

const sameProblem = (a: Diagnostic) => (b: Diagnostic) =>
  a.code === b.code && (a.path ?? "") === (b.path ?? "") && a.message === b.message;

export function problemLists(before: Checks | null | undefined, after: Checks | null | undefined): ProblemLists {
  const was = before?.diagnostics ?? null;
  const is = after?.diagnostics ?? null;
  const numbered = [...(was ?? []), ...(is ?? [])].some((problem) => /\[\d+\]/.test(problem.path ?? ""));
  if (!was || !is || numbered) return { kind: "sides", before: was, after: is };
  return {
    kind: "marked",
    after: is.map((problem) => ({ problem, isNew: !was.some(sameProblem(problem)) })),
    gone: was.filter((problem) => !is.some(sameProblem(problem))),
  };
}

/** How many requirements a side does not meet; null when it was not checked (absent or empty). */
export function requirementsNotMet(checks: Checks | null | undefined): number | null {
  const list = checks?.requirements;
  return list && list.length > 0 ? list.filter((requirement) => !requirement.met).length : null;
}

// ── Transitions ────────────────────────────────────────────────────────────────────────────

export function open(request: PanelRequest): PanelState {
  return trial({
    request,
    hash: request.expectedHash,
    newHash: null,
    units: null,
    lines: [],
    unticked: [],
    altered: {},
    tried: null,
    phase: "loading",
    problem: null,
    movedOn: false,
    afterLostSave: null,
    saveDidNotLand: false,
    lastAction: "other",
    lastAltered: null,
    saved: null,
    seq: 0,
    pending: null,
  });
}

/** Asks for a trial of what is ticked now, or for none when there is nothing that can be tried. */
function trial(state: PanelState): PanelState {
  const sent = positionsToSend(state);
  const none = state.units !== null && state.units.every((unit) => !isTicked(state, unit.id));
  if (none || sent.length === 0 || emptied(state).length > 0) {
    return { ...state, phase: state.units ? "ready" : state.phase, problem: null, pending: null, seq: state.seq + 1 };
  }
  const { tenantContext, irId, document } = state.request;
  const base = irId === null ? { document } : { irId, expectedHash: state.hash };
  return {
    ...state,
    phase: state.units ? "trying" : "loading",
    problem: null,
    seq: state.seq + 1,
    pending: {
      kind: "trial",
      seq: state.seq + 1,
      tool: TRIAL_TOOL,
      args: { tenantContext, ...base, operations: operationsFor(state, sent) },
      sent,
    },
  };
}

/** The checkboxes: changes joined, directly or through others, by a shared operation. */
function unitsFrom(changes: TrialChange[], sent: number[]): { units: Unit[]; lines: Line[] } {
  const linked = changes.every(
    (change) => (change.operation_indexes?.length ?? 0) > 0 && change.operation_indexes!.every((i) => i in sent),
  );
  if (!linked) {
    return { units: changes.length ? [{ id: "all", operations: sent }] : [], lines: changes.map((change) => ({ unit: "all", change })) };
  }
  const root = new Map<number, number>();
  const find = (i: number): number => (root.get(i) === undefined || root.get(i) === i ? i : find(root.get(i)!));
  for (const change of changes) {
    const [first, ...rest] = change.operation_indexes!.map((i) => sent[i]!);
    root.set(find(first!), find(first!));
    for (const other of rest) root.set(find(other), find(first!));
  }
  const groups = new Map<number, number[]>();
  for (const i of [...root.keys()].sort((a, b) => a - b)) groups.set(find(i), [...(groups.get(find(i)) ?? []), i]);
  const units = [...groups.values()].map((operations) => ({ id: `u${operations[0]}`, operations }));
  const unitFor = (change: TrialChange) =>
    units.find((unit) => unit.operations.includes(sent[change.operation_indexes![0]!]!))!.id;
  return { units, lines: changes.map((change) => ({ unit: unitFor(change), change })) };
}

const REFUSED: Record<string, TrialRefusal> = {
  strategy_shared_read_only: "shared",
  legacy_read_only: "legacy",
  not_found: "notFound",
};

function trialAnswered(state: PanelState, pending: Pending, answer: ToolAnswer): PanelState {
  const settled = { ...state, pending: null, phase: "ready" as const, afterLostSave: null, saveDidNotLand: false };
  const refused = (why: TrialRefusal, message: string): PanelState => ({
    ...settled,
    problem: { kind: "trialRefused", why, message },
  });
  if (answer.kind === "refused") return refused("request", answer.message);
  const value = answer.value;
  if (isTrialOk(value)) {
    const tried = { sent: pending.sent, operations: pending.args.operations as EditOperation[], answer: value };
    const read = { ...settled, tried, saveDidNotLand: state.afterLostSave !== null };
    if (state.units === null) return { ...read, ...unitsFrom(value.changes, pending.sent) };
    // Each ticked checkbox takes the lines this answer gives it; an unticked one keeps its last.
    const fresh: Line[] = value.changes.flatMap((change) => {
      const position = pending.sent[change.operation_indexes?.[0] ?? -1];
      const unit = state.units!.length === 1 && state.units![0]!.id === "all"
        ? state.units![0]
        : state.units!.find((u) => position !== undefined && u.operations.includes(position));
      return unit ? [{ unit: unit.id, change }] : [];
    });
    if (fresh.length !== value.changes.length) return { ...settled, problem: { kind: "trialNoAnswer" } };
    const lines = [...fresh];
    state.lines.forEach((line, at) => {
      if (!isTicked(state, line.unit)) lines.splice(Math.min(at, lines.length), 0, line);
    });
    return { ...read, lines };
  }
  if (!isRefusal(value)) return { ...settled, problem: { kind: "trialNoAnswer" } };
  if (value.code === "conflict") {
    // After a save that got no answer, a current hash equal to what the save would have stored
    // proves the strategy holds exactly these changes.
    if (state.afterLostSave !== null && value.currentHash === state.afterLostSave) {
      return { ...settled, phase: "held", saved: { ...counts(state), hash: value.currentHash } };
    }
    if (state.afterLostSave !== null) {
      return { ...settled, newHash: value.currentHash ?? null, problem: { kind: "conflict", message: value.message } };
    }
    if (value.currentHash && value.currentHash !== state.hash) {
      return trial({ ...state, hash: value.currentHash, movedOn: true });
    }
  }
  if (value.code !== "invalid_edit") return refused(REFUSED[value.code] ?? "other", value.message);
  // The refused operation, as a position in the proposal: the index counts in what this trial sent.
  const named = value.index === undefined ? undefined : pending.sent[value.index];
  const shown = (operation: number | undefined | null): operation is number =>
    typeof operation === "number" &&
    state.lines.some((line) => unitOf(state, line.unit)?.operations.includes(operation));
  const altered = Object.keys(state.altered).map(Number);
  const typed = state.lastAction === "alter" && state.lastAltered !== null ? state.lastAltered : altered[0];
  const afterAlter = state.lastAction === "alter" || (state.unticked.length === 0 && altered.length > 0);
  if (afterAlter && shown(typed)) {
    return { ...settled, problem: { kind: "lineRefused", operation: typed, cause: "alter", message: value.message } };
  }
  if (state.unticked.length > 0 && shown(named)) {
    return { ...settled, problem: { kind: "lineRefused", operation: named, cause: "untick", message: value.message } };
  }
  return refused(state.movedOn ? "noLongerFits" : "firstTrial", value.message);
}

const counts = (state: PanelState) => ({
  count: tickedLines(state),
  unticked: state.lines.length - tickedLines(state),
});

function saveAnswered(state: PanelState, answer: ToolAnswer): PanelState {
  const settled = { ...state, pending: null, phase: "ready" as const };
  if (answer.kind === "refused") return { ...settled, problem: { kind: "saveNotAllowed", message: answer.message } };
  const value = answer.value as { ok?: unknown; irContentHash?: unknown } | null;
  if (isRefusal(value)) {
    if (value.code !== "conflict") return { ...settled, problem: { kind: "saveRefused", message: value.message } };
    return { ...settled, newHash: value.currentHash ?? null, problem: { kind: "conflict", message: value.message } };
  }
  if (typeof value !== "object" || value === null || value.ok !== true) return lostSave(settled);
  const hash = typeof value.irContentHash === "string" ? value.irContentHash : null;
  return { ...settled, phase: "saved", saved: { ...counts(state), hash } };
}

const lostSave = (state: PanelState): PanelState => ({
  ...state,
  pending: null,
  phase: "ready",
  problem: { kind: "saveNoAnswer" },
  afterLostSave: state.tried?.answer.after_hash ?? null,
});

export function step(state: PanelState, event: PanelEvent): PanelState {
  const over = state.phase === "saved" || state.phase === "held" || state.phase === "discarded";
  const listShown = state.units !== null && state.phase !== "saving" && !over;
  switch (event.type) {
    case "answered":
    case "noAnswer": {
      const pending = state.pending;
      if (!pending || pending.seq !== event.seq) return state;
      if (event.type === "noAnswer") {
        if (pending.kind === "save") return lostSave(state);
        return { ...state, pending: null, phase: "ready", problem: { kind: "trialNoAnswer" } };
      }
      return pending.kind === "save" ? saveAnswered(state, event.answer) : trialAnswered(state, pending, event.answer);
    }
    case "toggle": {
      if (!listShown || !unitOf(state, event.unit)) return state;
      const unticking = isTicked(state, event.unit);
      const unticked = unticking ? [...state.unticked, event.unit] : state.unticked.filter((id) => id !== event.unit);
      return trial({ ...state, unticked, afterLostSave: null, lastAction: unticking ? "untick" : "other", lastAltered: null });
    }
    case "alter":
    case "undo": {
      if (!listShown) return state;
      const altered = { ...state.altered };
      if (event.type === "undo" || event.text.trim() === proposedText(state, event.operation)) delete altered[event.operation];
      else altered[event.operation] = event.text;
      if (altered[event.operation] === state.altered[event.operation]) return state;
      const typed = event.operation in altered;
      return trial({
        ...state,
        altered,
        afterLostSave: null,
        lastAction: typed ? "alter" : "other",
        lastAltered: typed ? event.operation : null,
      });
    }
    case "save": {
      if (!canSave(state) || !state.tried) return state;
      const { tenantContext, irId } = state.request;
      const { sent, operations, answer } = state.tried;
      const args = { tenantContext, irId, expectedHash: answer.base_hash, operations };
      const seq = state.seq + 1;
      return { ...state, phase: "saving", problem: null, seq, pending: { kind: "save", seq, tool: EDIT_TOOL, args, sent } };
    }
    case "tryAgain": {
      if (over || state.phase === "saving") return state;
      if (state.problem?.kind === "conflict") {
        return trial({ ...state, hash: state.newHash ?? state.hash, newHash: null, movedOn: true });
      }
      const again =
        state.problem?.kind === "trialNoAnswer" || state.problem?.kind === "saveNoAnswer" ||
        state.problem?.kind === "saveRefused" || (state.problem?.kind === "trialRefused" && state.problem.why === "request");
      return again ? trial(state) : state;
    }
    case "discard":
      if (over || state.phase === "saving") return state;
      return { ...state, phase: "discarded", pending: null, problem: null, seq: state.seq + 1 };
  }
}
