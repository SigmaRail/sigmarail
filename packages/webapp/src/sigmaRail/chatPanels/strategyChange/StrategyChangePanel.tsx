/**
 * The strategy change panel (ADR 0144): the changes an assistant proposes to one strategy, shown
 * in a chat app, where the person unticks or alters them and saves with their own click.
 *
 * The view places what the trial answers and makes the calls `panelModel` asks for. It never
 * saves on opening, on a timer or on Enter: only Save does. Words are in `words.ts`.
 */
import { useEffect, useId, useReducer, useRef, useState, type ReactNode, type Ref } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { TryAgainButton } from "../../components/TryAgainButton";
import { SLOT_NAMES } from "../../components/strategyV3/V3SlotTitle";
import { V3_SLOTS, type V3SlotKey } from "../../components/strategyV3/v3Document";
import { onlyPanelTools, type PanelHost } from "./panelHost";
import {
  alterable,
  canSave,
  fieldFault,
  heldText,
  noSave,
  open,
  problemLists,
  readsAsPercent,
  report,
  requirementsNotMet,
  saveOff,
  saveNeverRead,
  saveUnread,
  step,
  strategyName,
  tickedLines,
  type Line,
  type PanelEvent,
  type PanelRequest,
  type PanelState,
} from "./panelModel";
import { asPercent, PERCENT_OF_EQUITY, plainValue, type Checks, type Diagnostic, type TrialChange } from "./trialAnswer";
import { WORDS } from "./words";

type Group = "settings" | V3SlotKey;
const GROUPS: Group[] = ["settings", ...V3_SLOTS];
const groupOf = (item: string): Group => V3_SLOTS.find((slot) => item.startsWith(`${slot}.`)) ?? "settings";
const groupName = (group: Group) => (group === "settings" ? WORDS.settingsGroup : SLOT_NAMES[group]);

const FIRST_SHOWN = 5;
const LONG_VALUE = 80;
const RING = "rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";
/** A link: small text in a press area at least 44 points tall and wide. */
const LINK = `${RING} inline-flex min-h-11 min-w-11 items-center text-left text-accent underline underline-offset-2`;
const WIDE_BUTTON = "h-auto min-h-11 w-full whitespace-normal break-words py-2";

/** A value as the answer gives it, with its unit; a percent of equity is the one value the panel converts. */
function valueWords(value: unknown, change: Pick<TrialChange, "unit" | "display">): string | null {
  const plain = typeof value === "boolean" ? String(value) : plainValue(value);
  if (plain === undefined) return null;
  if (typeof plain === "number" && change.display === PERCENT_OF_EQUITY) return WORDS.percentOfEquity(asPercent(plain));
  return [String(plain), change.unit].filter((part) => part).join(" ");
}

type Side = { kind: "words"; text: string } | { kind: "raw"; text: string } | null;
type Which = "before" | "after";

const blank = (text: string | null | undefined): text is null | undefined | "" => !text || text.trim() === "";
const isRule = (item: string) => V3_SLOTS.some((slot) => item.startsWith(`${slot}.rule.`));

/**
 * The served words for one side of a change, or null when there are none. A rule is described by
 * its own line only: an added rule's entry also carries the slot's rule order, which is read apart.
 */
function description(change: TrialChange, which: Which): string | null {
  const lines = (change.described ?? []).filter((line) => !isRule(change.item) || line.path === change.item);
  return lines.map((line) => line[which]).filter((text) => !blank(text)).join(" ") || null;
}

/** The slot's rule order after the change, as served on the entry of a rule the changes add. */
function orderAfter(change: TrialChange): string | null {
  if (change.change !== "added" || !isRule(change.item)) return null;
  const slot = change.item.slice(0, change.item.indexOf("."));
  const text = change.described?.find((line) => line.path === `${slot}.order`)?.after;
  return blank(text) ? null : text;
}

/** One side of a change: its description, else its plain value with the unit, else the value as given. */
function side(change: TrialChange, which: Which): Side {
  if ((which === "before" && change.change === "added") || (which === "after" && change.change === "removed")) return null;
  const text = description(change, which);
  if (text !== null) return { kind: "words", text };
  // Described on the other side only: this side has no words, and its stored value would not read beside them.
  if (description(change, which === "before" ? "after" : "before") !== null) return { kind: "words", text: WORDS.unknown };
  const value = change[which];
  if (value === undefined) return { kind: "words", text: WORDS.unknown };
  if (change.item === "name" && typeof value === "string" && blank(value)) return { kind: "words", text: WORDS.untitled };
  const words = valueWords(value, change);
  return words === null ? { kind: "raw", text: JSON.stringify(value) } : { kind: "words", text: words };
}

/** The description that stands in a line's first row: an added or removed part's own, when it has one. */
const inHeadline = (change: TrialChange) =>
  change.change === "added" ? description(change, "after") : change.change === "removed" ? description(change, "before") : null;

/** A line's first row of words, which is also what its checkbox is named for. It always says what the line is. */
function headline(change: TrialChange): string {
  const kind = change.change === "added" ? WORDS.added : change.change === "removed" ? WORDS.removed : WORDS.changed;
  const text = inHeadline(change) ?? (blank(change.title) ? null : change.title);
  return text ? `${kind} ${text}` : WORDS.partOf(kind, groupName(groupOf(change.item)));
}

function RawValue({ text }: { text: string }) {
  const [shown, setShown] = useState(text.length <= LONG_VALUE);
  if (!shown) {
    return (
      <button type="button" className={LINK} aria-expanded={false} onClick={() => setShown(true)}>
        {WORDS.showValue}
      </button>
    );
  }
  return <code className="break-all font-mono text-xs">{text}</code>;
}

function SideRow({ label, value, children }: { label: string; value: Side; children?: ReactNode }) {
  if (!value && !children) return null;
  return (
    <div className="flex flex-wrap items-baseline gap-x-1.5 text-ink-muted">
      <span>{label}</span>
      {children ?? (value!.kind === "raw" ? <RawValue text={value!.text} /> : <span className="break-words">{value!.text}</span>)}
    </div>
  );
}

function Fold({ message }: { message: string }) {
  const [shown, setShown] = useState(false);
  const id = useId();
  return (
    <div>
      <button type="button" className={LINK} aria-expanded={shown} aria-controls={id} onClick={() => setShown(!shown)}>
        {WORDS.whatSigmaRailSaid}
      </button>
      {shown ? <p id={id} className="break-words text-ink-muted">{message}</p> : null}
    </div>
  );
}

type FieldProps = {
  state: PanelState;
  operation: number;
  change: TrialChange;
  dispatch: (event: PanelEvent) => void;
  field: Ref<HTMLInputElement>;
  /** The sentence that says why the field's text can't be tried, when there is one. */
  faultId: string | undefined;
};

/** A value's field. What it holds is the panel's state, so Save can wait for text that was not tried. */
function ValueField({ state, operation, change, dispatch, field, faultId }: FieldProps) {
  const percent = readsAsPercent(state, operation);
  const unit = percent ? WORDS.percentUnit : change.unit;
  const held = heldText(state, operation);
  const text = state.typing[operation] ?? held;
  const commit = () => {
    if (operation in state.typing) dispatch({ type: "alter", operation, text });
  };
  return (
    <>
      <Input
        ref={field}
        className="h-11 w-28 bg-surface-raised"
        inputMode={typeof plainValue(state.request.operations[operation]!.value) === "number" ? "decimal" : undefined}
        aria-label={WORDS.fieldName(change.title ?? null, percent ? WORDS.percentUnitSpoken : (change.unit ?? null))}
        aria-invalid={faultId ? true : undefined}
        aria-describedby={faultId}
        value={text}
        disabled={state.phase === "saving"}
        onChange={(event) => dispatch({ type: "typing", operation, text: event.target.value })}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
          if (event.key === "Escape") dispatch({ type: "typing", operation, text: held });
        }}
      />
      {unit ? <span>{unit}</span> : null}
    </>
  );
}

type Dispatch = (event: PanelEvent) => void;
const over = (state: PanelState) => state.phase === "saved" || state.phase === "held";
const locked = (state: PanelState) => state.phase === "saving" || over(state);

/** What sits under a line's first row: its two sides, its value's field, and what the person did to it. */
function LineBody({ state, line, dispatch }: { state: PanelState; line: Line; dispatch: Dispatch }) {
  const { change } = line;
  const ticked = !state.unticked.includes(line.unit);
  const operation = alterable(state, line);
  const mine = operation !== null && ticked;
  // Once the changes are saved, a value is read, not edited.
  const field = mine && !over(state);
  const fault = field ? fieldFault(state, operation) : null;
  const input = useRef<HTMLInputElement>(null);
  const faultId = useId();
  // Undo takes its own link away, so focus goes to the field it restored.
  const undo = mine ? (
    <button
      type="button"
      className={LINK}
      disabled={locked(state)}
      onClick={() => {
        dispatch({ type: "undo", operation });
        input.current?.focus();
      }}
    >
      {WORDS.undo}
    </button>
  ) : null;
  const before = side(change, "before");
  const after = side(change, "after");
  const raw = before?.kind === "raw" || after?.kind === "raw";
  const order = orderAfter(change);
  return (
    <>
      {raw ? <p className="text-ink-muted">{WORDS.noDescription}</p> : null}
      {inHeadline(change) !== null ? null : (
        <>
          <SideRow label={WORDS.was} value={before} />
          <SideRow label={WORDS.now} value={after}>
            {field ? (
              <ValueField state={state} operation={operation} change={change} dispatch={dispatch} field={input} faultId={fault ? faultId : undefined} />
            ) : undefined}
          </SideRow>
        </>
      )}
      {order ? <SideRow label={WORDS.ruleOrder(blank(change.title) ? null : change.title)} value={{ kind: "words", text: order }} /> : null}
      {fault ? (
        <div className="text-danger">
          <p id={faultId} role="alert">{fault === "empty" ? WORDS.emptied : WORDS.notANumber}</p>
          {undo}
        </div>
      ) : mine && operation in state.altered ? (
        <p className="text-ink-muted">
          {WORDS.altered(valueWords(state.request.operations[operation]!.value, change) ?? "")}{over(state) ? null : <> {undo}</>}
        </p>
      ) : null}
    </>
  );
}

/** One checkbox and every change it covers: those joined by a shared operation, ticked together. */
function Checkbox({
  state,
  lines,
  dispatch,
  refusalRef,
}: {
  state: PanelState;
  lines: Line[];
  dispatch: Dispatch;
  /** Where a refusal beside this change takes focus, when no sentence above the list says what happened. */
  refusalRef: Ref<HTMLDivElement>;
}) {
  const [first, ...rest] = lines;
  const unit = first!.unit;
  const ticked = !state.unticked.includes(unit);
  const operations = state.units?.find((u) => u.id === unit)?.operations ?? [];
  const refusal = state.problem?.kind === "lineRefused" && operations.includes(state.problem.operation) ? state.problem : null;
  const refusalId = useId();
  const headId = useId();
  const coveredId = useId();
  const several = rest.length > 0;
  const name = several
    ? WORDS.includeSeveral(lines.length)
    : WORDS.include(groupName(groupOf(first!.change.item)), headline(first!.change));
  // A checkbox that covers several lines is described by them; a refusal is tied to its checkbox.
  const describedBy = [several ? `${headId} ${coveredId}` : null, refusal ? refusalId : null].filter((id) => id).join(" ");
  return (
    <li className={!ticked || state.phase === "trying" ? "opacity-60" : ""} data-testid={`change-${first!.change.item}`}>
      {/* The press area is 44 points tall without pushing the line's own rows down. */}
      <label className="relative flex items-start gap-2 pb-0.5 pt-1 before:absolute before:inset-x-0 before:top-0 before:h-11 before:content-['']">
        <input
          type="checkbox"
          className="mt-0.5 h-4 w-4 shrink-0"
          aria-label={name}
          aria-describedby={describedBy || undefined}
          checked={ticked}
          disabled={locked(state)}
          onChange={() => dispatch({ type: "toggle", unit })}
        />
        <span id={headId} className="min-w-0 break-words">{headline(first!.change)}</span>
      </label>
      <div className="space-y-0.5 pb-1 pl-6">
        <div id={coveredId} className="space-y-0.5">
          <LineBody state={state} line={first!} dispatch={dispatch} />
          {rest.map((line, at) => {
            const group = groupOf(line.change.item);
            // A covered line in another group is read under that group's heading, not the checkbox's.
            const heading = group !== groupOf(lines[at]!.change.item);
            return (
              <div key={line.change.item} className="space-y-0.5 pt-1" data-testid={`change-${line.change.item}`}>
                {heading ? <h4 className={GROUP_HEADING}>{groupName(group)}</h4> : null}
                <p className="break-words">{headline(line.change)}</p>
                <LineBody state={state} line={line} dispatch={dispatch} />
              </div>
            );
          })}
        </div>
        {refusal ? (
          <div
            id={refusalId}
            role="alert"
            ref={refusalRef}
            tabIndex={-1}
            className={`border border-line bg-warn-soft p-2 text-ink ${RING}`}
          >
            <p>{REFUSED[refusal.cause]}</p>
            <Fold message={refusal.message} />
          </div>
        ) : null}
      </div>
    </li>
  );
}

const GROUP_HEADING = "text-xs font-semibold uppercase tracking-wide text-heading";

/** An error that came back in place of an answer, in full under its label. It may not be SigmaRail's. */
function CameBack({ error }: { error: string | null }) {
  if (!error?.trim()) return null;
  return (
    <>
      <p>{WORDS.whatCameBack}</p>
      <p className="break-words">{error}</p>
    </>
  );
}

/** The sentence beside a refused change: it names only a cause the person just saw. */
const REFUSED = {
  untick: WORDS.lineRefusedAfterUntick,
  alter: WORDS.lineRefusedAfterAlter,
  other: WORDS.lineRefusedOther,
  moved: WORDS.trialRefused.noLongerFits,
  movedUnknown: WORDS.trialRefused.noLongerFitsUnknown,
} as const;

const runs = (checks: Checks | null | undefined) =>
  checks?.runnable === true ? WORDS.yes : checks?.runnable === false ? WORDS.no : WORDS.unknown;
const count = (list: unknown[] | null | undefined) => (list ? String(list.length) : WORDS.unknown);

function ProblemList({ title, problems, marks }: { title?: string; problems: Diagnostic[] | null; marks?: boolean[] }) {
  return (
    <div>
      {title ? <p className="font-medium">{title}</p> : null}
      {problems === null ? <p className="text-ink-muted">{WORDS.unknown}</p> : null}
      <ul className="list-disc space-y-0.5 pl-5">
        {(problems ?? []).map((problem, at) => (
          <li key={`${problem.code}|${problem.path}|${problem.message}|${at}`} className="break-words">
            {marks?.[at] ? <strong>{WORDS.newProblem} </strong> : null}
            {problem.message}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ChecksBlock({ state }: { state: PanelState }) {
  const [more, setMore] = useState(false);
  const id = useId();
  if (state.problem?.kind === "lineRefused") return <p className="text-ink-muted">{WORDS.checksNotChecked}</p>;
  // A refusal that names no change: the list stays, so what was just done can be undone.
  if (state.problem?.kind === "listRefused") {
    return (
      <div role="alert" className="space-y-1 rounded border border-line bg-warn-soft p-2">
        <p>{WORDS.checksListRefused}</p>
        <Fold message={state.problem.message} />
      </div>
    );
  }
  // After a save found the strategy changed, the checks shown would be an older version's.
  if (state.problem?.kind === "conflict") return null;
  if (tickedLines(state) === 0) return <p className="text-ink-muted">{WORDS.checksNoneTicked}</p>;
  const before = state.tried?.answer.checks_before;
  const after = state.tried?.answer.checks_after;
  const lists = problemLists(before, after);
  const notMet = [requirementsNotMet(before), requirementsNotMet(after)];
  return (
    <div className="space-y-1">
      <p>{WORDS.canRun(runs(before), runs(after))}</p>
      <p className="flex items-baseline justify-between gap-2">
        <span>{WORDS.problems(count(before?.diagnostics), count(after?.diagnostics))}</span>
        <button type="button" className={LINK} aria-expanded={more} aria-controls={id} onClick={() => setMore(!more)}>
          {WORDS.more}
        </button>
      </p>
      {after?.runnable === false ? <p>{WORDS.cannotRunAfter}</p> : null}
      {more ? (
        <div id={id} className="space-y-2 rounded border border-line bg-surface-sunk p-2">
          {lists.kind === "marked" ? (
            <>
              <ProblemList problems={lists.after.map((entry) => entry.problem)} marks={lists.after.map((entry) => entry.isNew)} />
              {lists.gone.length ? <ProblemList title={WORDS.noLongerReported} problems={lists.gone} /> : null}
            </>
          ) : (
            <>
              <ProblemList title={WORDS.before} problems={lists.before} />
              <ProblemList title={WORDS.after} problems={lists.after} />
            </>
          )}
          {notMet[0] === null && notMet[1] === null ? (
            <p>{WORDS.requirementsNotChecked}</p>
          ) : (
            <>
              <p>{WORDS.requirementsNotMet(notMet[0] === null ? WORDS.unknown : String(notMet[0]), notMet[1] === null ? WORDS.unknown : String(notMet[1]))}</p>
              <p className="text-ink-muted">{WORDS.requirementsNeverBlock}</p>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

export type StrategyChangePanelProps = { request: PanelRequest; host: PanelHost };

export function StrategyChangePanel({ request, host }: StrategyChangePanelProps) {
  // The chat app may hand over a new host object at any time; a call already made is never made again for that.
  const latest = useRef(host);
  latest.current = host;
  const [state, dispatch] = useReducer(step, request, open);
  const [showAll, setShowAll] = useState(false);
  const [help, setHelp] = useState(true);

  // Make the one call the state asks for; an answer to a call that was replaced is dropped.
  const pending = state.pending;
  useEffect(() => {
    if (!pending) return;
    let current = true;
    onlyPanelTools(latest.current).callTool(pending.tool, pending.args).then(
      (answer) => current && dispatch({ type: "answered", seq: pending.seq, answer }),
      () => current && dispatch({ type: "noAnswer", seq: pending.seq }),
    );
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending?.seq]);

  // Tell the assistant what is ticked and whether it was saved, each time that settles.
  const settled = !pending && state.phase !== "loading" ? JSON.stringify(report(state)) : null;
  useEffect(() => {
    if (settled) onlyPanelTools(latest.current).tellAssistant(JSON.parse(settled));
  }, [settled]);

  // A button that goes away when pressed hands focus on: to the line that says the panel is trying,
  // then to the sentence that says what came of it. Never to Save, so a second press can't save
  // changes that haven't been read.
  const sentence = useRef<HTMLElement>(null);
  const moved = useRef<HTMLParagraphElement>(null);
  const beside = useRef<HTMLDivElement>(null);
  const waiting = useRef<HTMLElement>(null);
  const handOn = useRef<{ to: "sentence" | "moved"; waited: boolean } | null>(null);
  const press = (event: PanelEvent, to: "sentence" | "moved" = "sentence") => {
    handOn.current = { to, waited: false };
    dispatch(event);
  };
  useEffect(() => {
    const want = handOn.current;
    if (!want) return;
    if (pending) {
      if (!want.waited) (waiting.current ?? sentence.current)?.focus();
      want.waited = true;
      return;
    }
    ((want.to === "moved" ? (moved.current ?? beside.current) : null) ?? sentence.current ?? waiting.current)?.focus();
    handOn.current = null;
  });
  // The list locks when the strategy is found to hold the changes, whatever was pressed last: the
  // sentence that says so takes the focus a locked checkbox or field would drop.
  const found = state.phase === "held" || state.phase === "alreadyHeld";
  useEffect(() => {
    if (found) sentence.current?.focus();
  }, [found]);
  const offId = useId();

  const served = strategyName(state);
  // No name has arrived before the first answer; an answer without one is a different thing.
  const named = state.tried === null || served === null ? null : served.trim() || WORDS.untitled;
  const title = named ?? (state.tried === null ? WORDS.proposedChanges : WORDS.nameUnknown);
  // Not known whether a save went through: said until a trial reads it, or the person saves.
  const lost = state.afterLostSave;
  const unread = saveUnread(state);
  const status =
    state.phase === "alreadyHeld" || (state.phase === "loading" && !state.tried) ? null
    : state.phase === "saved" || state.phase === "held" ? WORDS.status.saved
    : state.phase === "saving" ? WORDS.status.saving
    : lost ? WORDS.status.notConfirmed
    : state.phase === "discarded" ? WORDS.status.discarded
    : WORDS.status.notSaved;
  const problem = state.problem;
  const without = noSave(state);
  const total = state.lines.length;
  const ticked = tickedLines(state);
  const discard = (
    <Button type="button" variant="outline" className={WIDE_BUTTON} disabled={state.phase === "saving"} onClick={() => press({ type: "discard" })}>
      {WORDS.discard}
    </Button>
  );
  const tryAgain = <TryAgainButton className={WIDE_BUTTON} onClick={() => press({ type: "tryAgain" })} />;
  const off = saveOff(state);
  const save = (
    <>
      {off ? <p id={offId} className="text-ink-muted">{WORDS.saveOff[off]}</p> : null}
      <Button
        type="button"
        className={WIDE_BUTTON}
        disabled={!canSave(state)}
        aria-describedby={off ? offId : undefined}
        onClick={() => press({ type: "save" })}
      >
        {ticked === 0 ? WORDS.saveNone : WORDS.save(ticked, served ?? "")}
      </Button>
    </>
  );
  const warn = `space-y-1 border border-line bg-warn-soft p-2 ${RING}`;
  const said = { ref: sentence as Ref<never>, tabIndex: -1 };
  // While a save is not confirmed, no sentence says nothing was saved, and one sentence on screen
  // says the save is not known: above the list, or in the message that replaces the list. A later
  // save can only be pressed with that sentence above the list.
  const still = <p>{WORDS.stillNotKnown}</p>;

  let body: ReactNode;
  if (state.phase === "discarded") {
    body = <p role="status" className={RING} {...said}>{lost ? WORDS.discardedUnknown : WORDS.discarded}</p>;
  } else if (state.phase === "alreadyHeld") {
    body = <p role="status" className={RING} {...said}>{WORDS.alreadyHolds}</p>;
  } else if (problem?.kind === "trialRefused") {
    body = (
      <>
        <div role="alert" className={`space-y-1 ${RING}`} {...said}>
          <p>{WORDS.trialRefused[lost && problem.why === "other" ? "otherUnknown" : problem.why]}</p>
          {problem.why === "request" ? <CameBack error={problem.message} /> : null}
          {!lost || problem.why === "other" || problem.why === "noLongerFitsUnknown" ? null
            : problem.why === "notFound" ? still
            : <p>{WORDS.stillNotKnownFindOut}</p>}
          {problem.why === "request" ? null : <Fold message={problem.message} />}
        </div>
        <div className="space-y-2">{problem.why === "request" ? tryAgain : null}{discard}</div>
      </>
    );
  } else if (problem?.kind === "trialNoAnswer") {
    body = (
      <>
        <p role="alert" className={RING} {...said}>
          {lost ? WORDS.trialNoAnswerUnknown(unread && !lost.earlier) : WORDS.trialNoAnswer}
        </p>
        <div className="space-y-2">{tryAgain}{discard}</div>
      </>
    );
  } else if (without === "nothingChanged") {
    body = <div role="status" className="space-y-1"><p>{WORDS.nothingChanged}</p>{lost ? still : null}</div>;
  } else if (!state.tried) {
    body = <p role="status" className={RING} ref={waiting as Ref<HTMLParagraphElement>} tabIndex={-1}>{WORDS.loading}</p>;
  } else {
    // A checkbox sits in the group of its first change, in the groups' order.
    const boxes = (state.units ?? [])
      .map((unit) => GROUPS.flatMap((group) => state.lines.filter((line) => line.unit === unit.id && groupOf(line.change.item) === group)))
      .filter((lines) => lines.length > 0);
    const ordered = GROUPS.flatMap((group) => boxes.filter((lines) => groupOf(lines[0]!.change.item) === group));
    const refused = problem?.kind === "lineRefused" ? problem.operation : null;
    let before = 0;
    const folded = ordered.filter((lines) => {
      const first = before < FIRST_SHOWN;
      before += lines.length;
      const unit = state.units!.find((u) => u.id === lines[0]!.unit)!;
      return first || (refused !== null && unit.operations.includes(refused));
    });
    // The link is there only while it has something to fold.
    const folds = folded.length < ordered.length;
    const shown = showAll ? ordered : folded;
    // Above the list: that the strategy changed, and whether an earlier save is still not known.
    // "This is what the changes would do to the current version" is left out where that is no
    // longer so: the strategy changed again, or a refusal shows the changes can't all be made.
    // The first two say in their own words that the save is not known.
    const ownWords = problem?.kind === "conflict" || (problem?.kind === "lineRefused" && problem.cause === "movedUnknown");
    const refusedNow = problem?.kind === "lineRefused" || problem?.kind === "listRefused";
    const above =
      !saveNeverRead(state) ? (!state.movedOn || problem?.kind === "conflict" ? null : refusedNow ? WORDS.movedOnRefused : WORDS.movedOn)
      : ownWords ? null
      : state.movedOn && !refusedNow ? WORDS.movedOnUnknown
      : WORDS.stillNotKnown;
    body = (
      <>
        <div aria-live="polite" className={`text-ink-muted ${RING}`} ref={waiting as Ref<HTMLDivElement>} tabIndex={-1}>
          <p>{WORDS.ticked(ticked, total)}</p>
          {state.phase === "trying" ? <p>{WORDS.trying}</p> : null}
        </div>
        {above ? <p role="status" className={warn} ref={moved} tabIndex={-1}>{above}</p> : null}
        <div className="space-y-2">
          {GROUPS.map((group) => {
            const inGroup = shown.filter((lines) => groupOf(lines[0]!.change.item) === group);
            if (!inGroup.length) return null;
            return (
              <section key={group} aria-label={groupName(group)}>
                <h3 className={GROUP_HEADING}>{groupName(group)}</h3>
                <ul>
                  {inGroup.map((lines) => (
                    <Checkbox key={lines[0]!.unit} state={state} lines={lines} dispatch={dispatch} refusalRef={beside} />
                  ))}
                </ul>
              </section>
            );
          })}
          {folds ? (
            // The last checkbox's press area reaches below its row: the link lies over it, so a press
            // anywhere on the link is the link's.
            <div className="relative">
              <button type="button" className={LINK} aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
                {showAll ? WORDS.showFewer : WORDS.showAll(total)}
              </button>
            </div>
          ) : null}
          {over(state) ? null : (
            <p className="flex items-center gap-2 text-ink-muted">
              <button type="button" className={`${LINK} justify-center`} aria-expanded={help} onClick={() => setHelp(!help)}>
                {WORDS.help}
              </button>
              {help ? <span>{WORDS.askAssistant}</span> : null}
            </p>
          )}
        </div>
        <ChecksBlock state={state} />
        {over(state) ? null : without === "neverSaved" ? <p>{WORDS.neverSaved}</p> : without === "nameUnknown" ? <p>{WORDS.nameUnknownNoSave}</p> : null}
        {problem?.kind === "conflict" ? (
          <div role="alert" className={warn} {...said}>
            <p>{lost ? WORDS.conflictUnknown : WORDS.conflict}</p>
            <Fold message={problem.message} />
          </div>
        ) : problem?.kind === "saveRefused" ? (
          <div role="alert" className={warn} {...said}>
            <p>{lost ? WORDS.saveRefusedUnknown : WORDS.saveRefused}</p>
            <Fold message={problem.message} />
          </div>
        ) : unread ? (
          state.saveError === null ? (
            <p role="alert" className={warn} {...said}>{WORDS.saveNoAnswer}</p>
          ) : (
            <div role="alert" className={warn} {...said}>
              <p>{WORDS.saveError}</p>
              <CameBack error={state.saveError} />
            </div>
          )
        ) : state.saveDidNotLand && state.phase === "ready" ? (
          // A save before that one is still not known: the sentence above the list says so.
          state.saveError?.trim() ? (
            // Save may bring the same error again, and the person needs it to tell the assistant.
            <div className="space-y-1 border border-line bg-warn-soft p-2">
              <p role="status" className={RING} {...said}>{lost ? WORDS.lastSaveStoredNothing : WORDS.notSavedAfterAll}</p>
              <CameBack error={state.saveError} />
            </div>
          ) : (
            <p role="status" className={warn} {...said}>{lost ? WORDS.lastSaveStoredNothing : WORDS.notSavedAfterAll}</p>
          )
        ) : state.triedAgain && state.phase === "ready" && !lost ? (
          <p role="status" className={warn} {...said}>{WORDS.triedAgain}</p>
        ) : null}
        {state.phase === "held" && state.saved ? (
          <p role="status" className={RING} {...said}>
            {state.saved.changedAfter ? WORDS.holdsSaved(state.saved.count) : WORDS.holdsChanges}
          </p>
        ) : state.phase === "saved" && state.saved ? (
          <div role="status" className={`space-y-1 ${RING}`} {...said}>
            <p>{WORDS.saved(state.saved.count, served ?? "")}</p>
            {state.saved.unticked > 0 ? <p>{WORDS.unsaved(state.saved.unticked)}</p> : null}
          </div>
        ) : (
          <div className="space-y-2">
            {problem?.kind === "conflict" ? (
              <Button type="button" className={WIDE_BUTTON} onClick={() => press({ type: "tryAgain" }, "moved")}>
                {WORDS.tryAgainOnNew}
              </Button>
            ) : unread || problem?.kind === "saveRefused" ? (
              tryAgain
            ) : without || (problem?.kind === "lineRefused" && problem.cause === "movedUnknown") ? null : (
              save
            )}
            {discard}
          </div>
        )}
      </>
    );
  }

  return (
    <section
      aria-label={WORDS.region(named, status)}
      className="mx-auto w-full max-w-[480px] space-y-3 bg-surface-raised p-3 text-sm text-ink"
      data-testid="strategy-change-panel"
    >
      <header className="flex items-start justify-between gap-3">
        <h2 className="min-w-0 break-words text-[15px] font-semibold leading-tight text-heading">{title}</h2>
        {status ? <span role="status" className="shrink-0 text-ink-muted">{status}</span> : null}
      </header>
      {body}
    </section>
  );
}
