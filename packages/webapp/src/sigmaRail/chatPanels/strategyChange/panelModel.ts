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

export type RefusalCause = "untick" | "alter" | "other" | "moved";

export type Problem =
  | { kind: "trialRefused"; why: TrialRefusal; message: string }
  | { kind: "trialNoAnswer" }
  /**
   * The trial refused a list that is shown; `operation` is the proposal's position to show it beside.
   * `cause` is what the person last did: an untick, a value, anything else, or a retry on a new version.
   */
  | { kind: "lineRefused"; operation: number; cause: RefusalCause; message: string }
  /** The same, when the refusal names no line that is shown: the list stays, so a change can be ticked again. */
  | { kind: "listRefused"; message: string }
  | { kind: "conflict"; message: string }
  /** A request error with no code on Save, such as a permission. */
  | { kind: "saveNotAllowed"; message: string }
  | { kind: "saveRefused"; message: string }
  | { kind: "saveNoAnswer" };

/** The last trial that was answered: what Save would send, and what it would store. */
export type Tried = { sent: number[]; operations: EditOperation[]; answer: TrialOk };

/** What a save that got no answer sent, kept until a trial shows what became of it. */
export type LostSave = {
  /** The hash that save would have stored: its trial's `after_hash`. */
  hash: string;
  units: Unit[] | null;
  lines: Line[];
  unticked: string[];
  altered: Record<number, Altered>;
  tried: Tried;
};

/** A typed value, and whether it was typed as a percent: kept with it, so it is sent the same way later. */
export type Altered = { text: string; percent: boolean };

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
  /** What the person put in a value's field and had tried, by the operation's position in the proposal. */
  altered: Record<number, Altered>;
  /** Text in a field that has not been tried yet. Save is not offered while any is here. */
  typing: Record<number, string>;
  tried: Tried | null;
  /** `held`: a save got no answer, and the strategy was then found to hold exactly these changes. */
  phase: "loading" | "trying" | "ready" | "saving" | "saved" | "held" | "discarded";
  problem: Problem | null;
  /** The strategy changed after the changes were first shown, and they were tried again on it. */
  movedOn: boolean;
  /** A save got no answer. Kept until a trial answers or says the strategy changed, which reads what became of it. */
  afterLostSave: LostSave | null;
  /** A save got no answer, and the trial after it answered: the save did not land. */
  saveDidNotLand: boolean;
  /** `retry`: the changes were tried again on a newer version of the strategy. */
  lastAction: "untick" | "alter" | "other" | "retry";
  lastAltered: number | null;
  saved: { count: number; unticked: number; hash: string | null } | null;
  seq: number;
  pending: Pending | null;
};

export type PanelEvent =
  | { type: "toggle"; unit: string }
  /** Text typed in a field, not yet tried. */
  | { type: "typing"; operation: number; text: string }
  /** Enter in a field, or leaving it: its text is tried. */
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

export type FieldFault = "empty" | "notNumber";

/** The value an altered field stands for, or why it holds nothing that can be sent. */
function alteredValue(proposed: unknown, { text, percent }: Altered): { value: unknown } | FieldFault {
  const typed = text.trim();
  if (typed === "") return "empty";
  if (typeof plainValue(proposed) !== "number") return { value: inFormOf(proposed, typed) };
  if (!DECIMAL.test(typed)) return "notNumber";
  // A percent moves its decimal point two places in the text, so 7 is sent as 0.07 and not 0.07000000000000001.
  const number = Number(percent ? `${typed}e-2` : typed);
  return Number.isFinite(number) ? { value: inFormOf(proposed, number) } : "notNumber";
}

const DECIMAL = /^[+-]?(\d+\.?\d*|\.\d+)$/;

const read = (state: PanelState, i: number) => alteredValue(state.request.operations[i]!.value, state.altered[i]!);

/** Why an altered field's text can't be sent: it is empty, or a number field holds something else. */
export function fieldFault(state: PanelState, operation: number): FieldFault | null {
  if (!(operation in state.altered)) return null;
  const value = read(state, operation);
  return typeof value === "string" ? value : null;
}

/** Ticked operations whose field holds nothing to send: nothing is tried until each is put right. */
export function emptied(state: PanelState): number[] {
  return positionsToSend(state).filter((i) => fieldFault(state, i) !== null);
}

/** The text a field holds once tried: what the person had tried, or the proposed value. */
export const heldText = (state: PanelState, operation: number) =>
  state.altered[operation]?.text ?? proposedText(state, operation);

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
    const value = i in state.altered ? read(state, i) : null;
    // A field at fault is never tried or saved; where it is only reported, the operation reads as proposed.
    return value !== null && typeof value !== "string" ? { ...operation, value: value.value } : operation;
  });
}

export const tickedLines = (state: PanelState) => state.lines.filter((line) => isTicked(state, line.unit)).length;

/** The name to show: the answer's, `""` when it is served empty, null when the answer has none. */
export const strategyName = (state: PanelState): string | null => state.tried?.answer.name ?? null;

/** Why Save is not offered at all, whatever is ticked. */
export function noSave(state: PanelState): "nothingChanged" | "neverSaved" | "nameUnknown" | null {
  if (state.request.operations.length === 0) return "nothingChanged";
  if (!state.tried) return null;
  if (state.lines.length === 0) return "nothingChanged";
  if (state.tried.answer.base_hash === null || state.request.irId === null) return "neverSaved";
  return strategyName(state) === null ? "nameUnknown" : null;
}

export function canSave(state: PanelState): boolean {
  const blocking = state.problem && state.problem.kind !== "saveNotAllowed";
  return (
    state.phase === "ready" && !blocking && state.tried !== null && noSave(state) === null &&
    tickedLines(state) > 0 && state.tried.operations.length > 0 && emptied(state).length === 0 &&
    // Save sends the list the last trial tried, so it waits for text still in a field to be tried,
    // and for a save that got no answer to be read.
    Object.keys(state.typing).length === 0 && state.afterLostSave === null
  );
}

export function report(state: PanelState): PanelReport {
  return {
    status:
      state.phase === "saved" ? "saved"
      : state.phase === "held" ? "holds_changes"
      : state.phase === "discarded" ? "discarded"
      : "not_saved",
    tickedOperations:
      state.phase === "saved" || state.phase === "held" ? (state.tried?.operations ?? [])
      : state.phase === "discarded" || tickedLines(state) === 0 ? []
      : operationsFor(state, positionsToSend(state)),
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
    typing: {},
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
    // A proposal with no operations is never tried: there is nothing it could change.
    const phase = state.units || sent.length === 0 ? "ready" : state.phase;
    return { ...state, phase, problem: null, pending: null, seq: state.seq + 1 };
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

/**
 * The checkboxes after a later answer: those there were, joined where this answer says one change
 * is made by operations of two of them, and one more for an operation that makes a change for the
 * first time. An unticked checkbox was not sent, so it keeps its operations and its last lines.
 */
function unitsAfter(state: PanelState, changes: TrialChange[], sent: number[]): { units: Unit[]; lines: Line[] } | null {
  const fresh = unitsFrom(changes, sent);
  const one = (units: Unit[]) => units.length === 1 && units[0]!.id === "all";
  if (one(state.units!)) return fresh;
  // Every line shared one checkbox only when an answer could not say which operations make which change.
  if (one(fresh.units)) return null;
  const root = new Map<number, number>();
  const find = (i: number): number => (root.get(i) === undefined || root.get(i) === i ? i : find(root.get(i)!));
  for (const { operations } of [...state.units!, ...fresh.units]) {
    const first = find(operations[0]!);
    root.set(first, first);
    for (const other of operations.slice(1)) root.set(find(other), first);
  }
  const groups = new Map<number, number[]>();
  for (const i of [...root.keys()].sort((a, b) => a - b)) groups.set(find(i), [...(groups.get(find(i)) ?? []), i]);
  const units = [...groups.values()].map((operations) => ({ id: `u${operations[0]}`, operations }));
  const unitFor = (operation: number) => units.find((unit) => unit.operations.includes(operation))!.id;
  const lines: Line[] = fresh.lines.map((line) => ({
    unit: unitFor(fresh.units.find((unit) => unit.id === line.unit)!.operations[0]!),
    change: line.change,
  }));
  // An unticked line goes back after the line it followed.
  let after = -1;
  for (const line of state.lines) {
    if (isTicked(state, line.unit)) {
      const at = lines.findIndex((l) => l.change.item === line.change.item);
      if (at !== -1) after = at;
    } else {
      after += 1;
      lines.splice(after, 0, line);
    }
  }
  return { units, lines };
}

const REFUSED: Record<string, TrialRefusal> = {
  strategy_shared_read_only: "shared",
  legacy_read_only: "legacy",
  not_found: "notFound",
};

function trialAnswered(state: PanelState, pending: Pending, answer: ToolAnswer): PanelState {
  const settled = { ...state, pending: null, phase: "ready" as const, saveDidNotLand: false };
  const refused = (why: TrialRefusal, message: string): PanelState => ({
    ...settled,
    problem: { kind: "trialRefused", why, message },
  });
  if (answer.kind === "refused") return refused("request", answer.message);
  const value = answer.value;
  const lost = state.afterLostSave;
  if (isTrialOk(value)) {
    const tried = { sent: pending.sent, operations: pending.args.operations as EditOperation[], answer: value };
    // An answer on the hash a lost save was sent with: the strategy still has that hash, so the save did not land.
    const read = { ...settled, tried, afterLostSave: null, saveDidNotLand: lost !== null };
    if (state.units === null) return { ...read, ...unitsFrom(value.changes, pending.sent) };
    const next = unitsAfter(state, value.changes, pending.sent);
    return next ? { ...read, ...next } : { ...settled, problem: { kind: "trialNoAnswer" } };
  }
  if (!isRefusal(value)) return { ...settled, problem: { kind: "trialNoAnswer" } };
  if (value.code === "conflict") {
    if (lost !== null) {
      // A current hash equal to what the lost save would have stored proves the strategy holds
      // exactly what that save sent, whatever was ticked or typed since.
      if (value.currentHash === lost.hash) {
        const { hash, ...sent } = lost;
        const held = { ...settled, ...sent, typing: {}, afterLostSave: null };
        return { ...held, phase: "held", saved: { ...counts(held), hash } };
      }
      return {
        ...settled,
        afterLostSave: null,
        newHash: value.currentHash ?? null,
        problem: { kind: "conflict", message: value.message },
      };
    }
    if (value.currentHash && value.currentHash !== state.hash) {
      return trial({ ...state, hash: value.currentHash, movedOn: true, lastAction: "retry" });
    }
  }
  if (value.code !== "invalid_edit") return refused(REFUSED[value.code] ?? "other", value.message);
  const inPlace = () => refused(state.movedOn ? "noLongerFits" : "firstTrial", value.message);
  if (state.units === null) return inPlace();
  // The refused operation, as a position in the proposal: the index counts in what this trial sent.
  const named = typeof value.index === "number" ? pending.sent[value.index] : undefined;
  const shown = (operation: number | undefined | null): operation is number =>
    typeof operation === "number" &&
    state.lines.some((line) => unitOf(state, line.unit)?.operations.includes(operation));
  const beside = (operation: number, cause: RefusalCause): PanelState => ({
    ...settled,
    problem: { kind: "lineRefused", operation, cause, message: value.message },
  });
  // The sentence names only what the person just did, never a cause worked out from older acts.
  if (state.lastAction === "alter" && shown(state.lastAltered)) return beside(state.lastAltered, "alter");
  if (shown(named)) {
    return beside(named, state.lastAction === "untick" ? "untick" : state.lastAction === "retry" ? "moved" : "other");
  }
  if (state.lastAction === "retry") return inPlace();
  return { ...settled, problem: { kind: "listRefused", message: value.message } };
}

const counts = (state: PanelState) => ({
  count: tickedLines(state),
  unticked: state.lines.length - tickedLines(state),
});

function saveAnswered(state: PanelState, answer: ToolAnswer): PanelState {
  const settled = { ...state, pending: null, phase: "ready" as const };
  if (answer.kind === "refused") return { ...settled, problem: { kind: "saveNotAllowed", message: answer.message } };
  const value = answer.value as { ok?: unknown; saved?: unknown; irContentHash?: unknown } | null;
  if (isRefusal(value)) {
    if (value.code !== "conflict") return { ...settled, problem: { kind: "saveRefused", message: value.message } };
    return { ...settled, newHash: value.currentHash ?? null, problem: { kind: "conflict", message: value.message } };
  }
  // Only an answer that says it saved is read as saved; anything else is a save with no answer.
  if (typeof value !== "object" || value === null || value.ok !== true || value.saved === false) return lostSave(settled);
  const hash = typeof value.irContentHash === "string" ? value.irContentHash : null;
  return { ...settled, phase: "saved", saved: { ...counts(state), hash } };
}

function lostSave(state: PanelState): PanelState {
  const { units, lines, unticked, altered, tried } = state;
  return {
    ...state,
    pending: null,
    phase: "ready",
    problem: { kind: "saveNoAnswer" },
    afterLostSave: tried && { hash: tried.answer.after_hash, units, lines, unticked, altered, tried },
  };
}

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
      // An unticked change's field is closed, so text left in it is dropped.
      const typing = { ...state.typing };
      if (unticking) for (const i of unitOf(state, event.unit)!.operations) delete typing[i];
      return trial({ ...state, unticked, typing, lastAction: unticking ? "untick" : "other", lastAltered: null });
    }
    case "typing": {
      if (!listShown) return state;
      const typing = { ...state.typing };
      if (event.text === heldText(state, event.operation)) delete typing[event.operation];
      else typing[event.operation] = event.text;
      return typing[event.operation] === state.typing[event.operation] ? state : { ...state, typing };
    }
    case "alter":
    case "undo": {
      if (!listShown) return state;
      const altered = { ...state.altered };
      const typing = { ...state.typing };
      delete typing[event.operation];
      if (event.type === "undo" || event.text.trim() === proposedText(state, event.operation)) delete altered[event.operation];
      else altered[event.operation] = { text: event.text, percent: readsAsPercent(state, event.operation) };
      if (altered[event.operation]?.text === state.altered[event.operation]?.text) {
        return event.operation in state.typing ? { ...state, typing } : state;
      }
      const typed = event.operation in altered;
      return trial({
        ...state,
        altered,
        typing,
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
        return trial({ ...state, hash: state.newHash ?? state.hash, newHash: null, movedOn: true, lastAction: "retry" });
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
