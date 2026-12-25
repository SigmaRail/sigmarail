/**
 * The strategy change panel (ADR 0144): the changes an assistant proposes to one strategy, shown
 * in a chat app, where the person unticks or alters them and saves with their own click.
 *
 * The view places what the trial answers and makes the calls `panelModel` asks for. It never
 * saves on opening, on a timer or on Enter: only Save does. Words are in `words.ts`.
 */
import { useEffect, useId, useMemo, useReducer, useState, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Input } from "@sb/webapp-core/components/ui/input";
import { TryAgainButton } from "../../components/TryAgainButton";
import { SLOT_NAMES } from "../../components/strategyV3/V3SlotTitle";
import { V3_SLOTS, type V3SlotKey } from "../../components/strategyV3/v3Document";
import { onlyPanelTools, type PanelHost } from "./panelHost";
import {
  alterable,
  canSave,
  emptied,
  noSave,
  open,
  problemLists,
  proposedText,
  readsAsPercent,
  report,
  requirementsNotMet,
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
const LINK = "rounded text-left text-accent underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";
const WIDE_BUTTON = "h-auto min-h-11 w-full whitespace-normal break-words py-2";

/** A value as the answer gives it, with its unit; a percent of equity is the one value the panel converts. */
function valueWords(value: unknown, change: Pick<TrialChange, "unit" | "display">): string | null {
  const plain = typeof value === "boolean" ? String(value) : plainValue(value);
  if (plain === undefined) return null;
  if (typeof plain === "number" && change.display === PERCENT_OF_EQUITY) return WORDS.percentOfEquity(asPercent(plain));
  return [String(plain), change.unit].filter((part) => part).join(" ");
}

type Side = { kind: "words"; text: string } | { kind: "raw"; text: string } | null;

/** One side of a change: its description, else its plain value with the unit, else the value as given. */
function side(change: TrialChange, which: "before" | "after"): Side {
  if ((which === "before" && change.change === "added") || (which === "after" && change.change === "removed")) return null;
  const described = (change.described ?? []).map((part) => part[which]).filter((text): text is string => !!text);
  if (change.described?.length) return { kind: "words", text: described.join(" ") || WORDS.unknown };
  const value = change[which];
  if (value === undefined) return { kind: "words", text: WORDS.unknown };
  const words = valueWords(value, change);
  return words === null ? { kind: "raw", text: JSON.stringify(value) } : { kind: "words", text: words };
}

/** A line's first row of words, which is also what its checkbox is named for. */
function headline(change: TrialChange): string {
  const kind = change.change === "added" ? WORDS.added : change.change === "removed" ? WORDS.removed : WORDS.changed;
  const only = change.change === "added" ? side(change, "after") : change.change === "removed" ? side(change, "before") : null;
  const text = only?.kind === "words" && change.described?.length ? only.text : change.title;
  return text ? `${kind} ${text}` : kind;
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
  return (
    <details className="mt-1">
      <summary className={`${LINK} cursor-pointer`}>{WORDS.whatSigmaRailSaid}</summary>
      <p className="mt-1 break-words text-ink-muted">{message}</p>
    </details>
  );
}

function ValueField({ state, operation, change, dispatch }: { state: PanelState; operation: number; change: TrialChange; dispatch: (event: PanelEvent) => void }) {
  const percent = readsAsPercent(state, operation);
  const unit = percent ? WORDS.percentUnit : change.unit;
  const held = state.altered[operation] ?? proposedText(state, operation);
  const [draft, setDraft] = useState(held);
  useEffect(() => setDraft(held), [held]);
  const commit = () => dispatch({ type: "alter", operation, text: draft });
  return (
    <>
      <Input
        className="h-9 w-28 bg-surface-raised"
        inputMode={typeof plainValue(state.request.operations[operation]!.value) === "number" ? "decimal" : undefined}
        aria-label={WORDS.fieldName(change.title ?? null, percent ? WORDS.percentUnitSpoken : (change.unit ?? null))}
        value={draft}
        disabled={state.phase === "saving"}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") commit();
          if (event.key === "Escape") setDraft(held);
        }}
      />
      {unit ? <span>{unit}</span> : null}
    </>
  );
}

type Dispatch = (event: PanelEvent) => void;
const locked = (state: PanelState) => state.phase === "saving" || state.phase === "saved" || state.phase === "held";

/** What sits under a line's first row: its two sides, its value's field, and what the person did to it. */
function LineBody({ state, line, dispatch }: { state: PanelState; line: Line; dispatch: Dispatch }) {
  const { change } = line;
  const ticked = !state.unticked.includes(line.unit);
  const operation = alterable(state, line);
  const field = operation !== null && ticked;
  const before = side(change, "before");
  const after = side(change, "after");
  const raw = before?.kind === "raw" || after?.kind === "raw";
  const inHeadline = !!change.described?.length && (change.change === "added" || change.change === "removed");
  return (
    <>
      {raw ? <p className="text-ink-muted">{WORDS.noDescription}</p> : null}
      {inHeadline ? null : (
        <>
          <SideRow label={WORDS.was} value={before} />
          <SideRow label={WORDS.now} value={after}>
            {field ? <ValueField state={state} operation={operation} change={change} dispatch={dispatch} /> : undefined}
          </SideRow>
        </>
      )}
      {field && emptied(state).includes(operation) ? (
        <p role="alert" className="text-danger">{WORDS.emptied}</p>
      ) : field && operation in state.altered ? (
        <p className="text-ink-muted">
          {WORDS.altered(valueWords(state.request.operations[operation]!.value, change) ?? "")}{" "}
          <button type="button" className={LINK} disabled={locked(state)} onClick={() => dispatch({ type: "undo", operation })}>
            {WORDS.undo}
          </button>
        </p>
      ) : null}
    </>
  );
}

/** One checkbox and every change it covers: those joined by a shared operation, ticked together. */
function Checkbox({ state, lines, dispatch }: { state: PanelState; lines: Line[]; dispatch: Dispatch }) {
  const [first, ...rest] = lines;
  const unit = first!.unit;
  const ticked = !state.unticked.includes(unit);
  const operations = state.units?.find((u) => u.id === unit)?.operations ?? [];
  const refusal = state.problem?.kind === "lineRefused" && operations.includes(state.problem.operation) ? state.problem : null;
  const refusalId = useId();
  const name = lines.map((line) => WORDS.include(groupName(groupOf(line.change.item)), headline(line.change))).join(" ");
  return (
    <li className={!ticked || state.phase === "trying" ? "opacity-60" : ""} data-testid={`change-${first!.change.item}`}>
      <label className="flex min-h-11 items-start gap-2 py-1">
        <input
          type="checkbox"
          className="mt-0.5 h-4 w-4 shrink-0"
          aria-label={name}
          aria-describedby={refusal ? refusalId : undefined}
          checked={ticked}
          disabled={locked(state)}
          onChange={() => dispatch({ type: "toggle", unit })}
        />
        <span className="min-w-0 break-words">{headline(first!.change)}</span>
      </label>
      <div className="space-y-0.5 pb-1 pl-6">
        <LineBody state={state} line={first!} dispatch={dispatch} />
        {rest.map((line) => (
          <div key={line.change.item} className="space-y-0.5 pt-1" data-testid={`change-${line.change.item}`}>
            <p className="break-words">{headline(line.change)}</p>
            <LineBody state={state} line={line} dispatch={dispatch} />
          </div>
        ))}
        {refusal ? (
          <div id={refusalId} role="alert" className="rounded border border-line bg-warn-soft p-2 text-ink">
            <p>{refusal.cause === "untick" ? WORDS.lineRefusedAfterUntick : WORDS.lineRefusedAfterAlter}</p>
            <Fold message={refusal.message} />
          </div>
        ) : null}
      </div>
    </li>
  );
}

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
  if (tickedLines(state) === 0) return <p className="text-ink-muted">{WORDS.checksNoneTicked}</p>;
  const before = state.tried?.answer.checks_before;
  const after = state.tried?.answer.checks_after;
  const lists = problemLists(before, after);
  const notMet = [requirementsNotMet(before), requirementsNotMet(after)];
  const unmet = (checks: Checks | null | undefined) => (checks?.requirements ?? []).filter((r) => !r.met);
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
              {([[WORDS.before, before], [WORDS.after, after]] as const).map(([title, checks]) =>
                unmet(checks).length ? (
                  <div key={title}>
                    <p className="font-medium">{title}</p>
                    <ul className="list-disc pl-5">
                      {unmet(checks).map((requirement) => (
                        <li key={requirement.id}><code className="break-all font-mono text-xs">{requirement.id}</code></li>
                      ))}
                    </ul>
                  </div>
                ) : null,
              )}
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
  const guarded = useMemo(() => onlyPanelTools(host), [host]);
  const [state, dispatch] = useReducer(step, request, open);
  const [showAll, setShowAll] = useState(false);
  const [help, setHelp] = useState(true);

  // Make the one call the state asks for; an answer to a call that was replaced is dropped.
  const pending = state.pending;
  useEffect(() => {
    if (!pending) return;
    let current = true;
    guarded.callTool(pending.tool, pending.args).then(
      (answer) => current && dispatch({ type: "answered", seq: pending.seq, answer }),
      () => current && dispatch({ type: "noAnswer", seq: pending.seq }),
    );
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pending?.seq, guarded]);

  // Tell the assistant what is ticked and whether it was saved, each time that settles.
  const settled = !pending && state.phase !== "loading" ? JSON.stringify(report(state)) : null;
  useEffect(() => {
    if (settled) guarded.tellAssistant(JSON.parse(settled));
  }, [settled, guarded]);

  const served = strategyName(state);
  const name = served === null ? WORDS.nameUnknown : served.trim() || WORDS.untitled;
  const status =
    state.phase === "saved" ? WORDS.status.saved
    : state.phase === "discarded" ? WORDS.status.discarded
    : state.phase === "saving" ? WORDS.status.saving
    : state.phase === "held" || (state.phase === "loading" && !state.tried) ? null
    : WORDS.status.notSaved;
  const problem = state.problem;
  const without = noSave(state);
  const total = state.lines.length;
  const ticked = tickedLines(state);
  const discard = (
    <Button type="button" variant="outline" className={WIDE_BUTTON} disabled={state.phase === "saving"} onClick={() => dispatch({ type: "discard" })}>
      {WORDS.discard}
    </Button>
  );
  const tryAgain = <TryAgainButton className={WIDE_BUTTON} onClick={() => dispatch({ type: "tryAgain" })} />;
  const save = (
    <Button type="button" className={WIDE_BUTTON} disabled={!canSave(state)} onClick={() => dispatch({ type: "save" })}>
      {WORDS.save(ticked, served ?? "")}
    </Button>
  );
  const warn = "space-y-1 rounded border border-line bg-warn-soft p-2";

  let body: ReactNode;
  if (state.phase === "discarded") {
    body = <p role="status">{WORDS.discarded}</p>;
  } else if (problem?.kind === "trialRefused") {
    body = (
      <>
        <div role="alert" className="space-y-1">
          <p>{WORDS.trialRefused[problem.why]}</p>
          {problem.why === "request" ? <p className="break-words">{problem.message}</p> : <Fold message={problem.message} />}
        </div>
        <div className="space-y-2">{problem.why === "request" ? tryAgain : null}{discard}</div>
      </>
    );
  } else if (problem?.kind === "trialNoAnswer") {
    body = (
      <>
        <p role="alert">{WORDS.trialNoAnswer}</p>
        <div className="space-y-2">{tryAgain}{discard}</div>
      </>
    );
  } else if (!state.tried) {
    body = <p role="status">{WORDS.loading}</p>;
  } else if (without === "nothingChanged") {
    body = <p role="status">{WORDS.nothingChanged}</p>;
  } else {
    // A checkbox sits in the group of its first change, in the groups' order.
    const boxes = (state.units ?? [])
      .map((unit) => GROUPS.flatMap((group) => state.lines.filter((line) => line.unit === unit.id && groupOf(line.change.item) === group)))
      .filter((lines) => lines.length > 0);
    const ordered = GROUPS.flatMap((group) => boxes.filter((lines) => groupOf(lines[0]!.change.item) === group));
    const refused = problem?.kind === "lineRefused" ? problem.operation : null;
    let before = 0;
    const shown = ordered.filter((lines) => {
      const first = before < FIRST_SHOWN;
      before += lines.length;
      const unit = state.units!.find((u) => u.id === lines[0]!.unit)!;
      return showAll || first || (refused !== null && unit.operations.includes(refused));
    });
    const over = state.phase === "saved" || state.phase === "held";
    body = (
      <>
        <div aria-live="polite" className="text-ink-muted">
          <p>{WORDS.ticked(ticked, total)}</p>
          {state.phase === "trying" ? <p>{WORDS.trying}</p> : ticked === 0 ? <p>{WORDS.noneTicked}</p> : null}
        </div>
        {state.movedOn ? <p role="status" className={warn}>{WORDS.movedOn}</p> : null}
        <div className="space-y-2">
          {GROUPS.map((group) => {
            const inGroup = shown.filter((lines) => groupOf(lines[0]!.change.item) === group);
            if (!inGroup.length) return null;
            return (
              <section key={group} aria-label={groupName(group)}>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-muted">{groupName(group)}</h3>
                <ul>
                  {inGroup.map((lines) => (
                    <Checkbox key={lines[0]!.unit} state={state} lines={lines} dispatch={dispatch} />
                  ))}
                </ul>
              </section>
            );
          })}
          {total > FIRST_SHOWN && !showAll ? (
            <button type="button" className={LINK} onClick={() => setShowAll(true)}>
              {WORDS.showAll(total)}
            </button>
          ) : null}
          <p className="flex items-baseline gap-2 text-ink-muted">
            <button type="button" className={LINK} aria-expanded={help} onClick={() => setHelp(!help)}>
              {WORDS.help}
            </button>
            {help ? <span>{WORDS.askAssistant}</span> : null}
          </p>
        </div>
        <ChecksBlock state={state} />
        {over ? null : without === "neverSaved" ? <p>{WORDS.neverSaved}</p> : without === "nameUnknown" ? <p>{WORDS.nameUnknownNoSave}</p> : null}
        {problem?.kind === "conflict" ? (
          <div role="alert" className={warn}>
            <p>{WORDS.conflict}</p>
            <Fold message={problem.message} />
          </div>
        ) : problem?.kind === "saveNotAllowed" ? (
          <div role="alert" className={warn}>
            <p>{WORDS.nothingSaved}</p>
            <p className="break-words">{problem.message}</p>
          </div>
        ) : problem?.kind === "saveRefused" ? (
          <div role="alert" className={warn}>
            <p>{WORDS.saveRefused}</p>
            <Fold message={problem.message} />
          </div>
        ) : problem?.kind === "saveNoAnswer" ? (
          <p role="alert" className={warn}>{WORDS.saveNoAnswer}</p>
        ) : state.saveDidNotLand && state.phase === "ready" ? (
          <p role="status" className={warn}>{WORDS.notSavedAfterAll}</p>
        ) : null}
        {state.phase === "held" ? (
          <p role="status">{WORDS.holdsChanges}</p>
        ) : state.phase === "saved" && state.saved ? (
          <div role="status" className="space-y-1">
            <p>{WORDS.saved(state.saved.count, served ?? "")}</p>
            {state.saved.unticked > 0 ? <p>{WORDS.unsaved(state.saved.unticked)}</p> : null}
          </div>
        ) : (
          <div className="space-y-2">
            {problem?.kind === "conflict" ? (
              <Button type="button" className={WIDE_BUTTON} onClick={() => dispatch({ type: "tryAgain" })}>
                {WORDS.tryAgainOnNew}
              </Button>
            ) : problem?.kind === "saveNoAnswer" || problem?.kind === "saveRefused" ? (
              tryAgain
            ) : without ? null : (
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
      aria-label={WORDS.region(name, status)}
      className="mx-auto w-full max-w-[480px] space-y-3 bg-surface-raised p-3 text-sm text-ink"
      data-testid="strategy-change-panel"
    >
      <header className="flex items-start justify-between gap-3">
        <h2 className="min-w-0 break-words text-[15px] font-semibold leading-tight">{name}</h2>
        {status ? <span role="status" className="shrink-0 text-ink-muted">{status}</span> : null}
      </header>
      {body}
    </section>
  );
}
