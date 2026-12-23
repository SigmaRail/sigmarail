import { type ReactNode, createContext, useContext, useEffect, useRef, useState } from "react";

import { useLearn } from "../../learn/LearnProvider";
import { type FieldChange, FieldNotice } from "../ruleFieldPicker/FieldNotice";
import type { PickableField } from "../ruleFieldPicker/fieldSearch";
import { type AddedField, canUndoAdd, isUndone, readsUniverse, returnField, undoAdd } from "./universeFields";
import { type V3Diagnostic, type V3Document, type V3Expr, diagnosticsUnder } from "./v3Document";

type LastPick = { added: AddedField; title: string; undone: boolean };

export type UniverseFieldPicks = {
  doc: V3Document;
  /** What the last pick that added a field changed, until Undo would no longer only undo it. */
  last: { path: string; change: FieldChange } | null;
  /** Whether this person has yet to add a field from a rule. */
  firstTime: boolean;
  /** Runs `edit`, which makes the rule at `path` read `field`, and returns the field from Universe in that same edit. */
  add: (pick: { path: string; field: PickableField; before: V3Expr }, edit: () => void) => void;
  undo: () => void;
  goToUniverse: () => void;
};

const PicksContext = createContext<UniverseFieldPicks | null>(null);

export function UniverseFieldPicksProvider({ picks, children }: { picks: UniverseFieldPicks; children: ReactNode }) {
  return <PicksContext.Provider value={picks}>{children}</PicksContext.Provider>;
}

/** Null outside a strategy, such as in the Screener, where there is no Universe to add to. */
export function useUniverseFieldPicks(): UniverseFieldPicks | null {
  return useContext(PicksContext);
}

const isInside = (path: string, expression: string) => path === expression || path.startsWith(`${expression}.`);

/** Puts the focus on the field at `path`, or on its expression's closed line. Paths hold rule ids, which are free text. */
function focusField(path: string) {
  const places = [...document.querySelectorAll<HTMLElement>("[data-path]")];
  const at = (wanted: string) => places.find((place) => place.dataset.path === wanted);
  const closed = places.find((place) => {
    const [, expression] = /^(.*):open$/.exec(place.dataset.path!) ?? [];
    return expression !== undefined && isInside(path, expression);
  });
  (at(`${path}:field`)?.querySelector("button") ?? closed)?.focus();
}

/**
 * Scrolls to the problem Check reports at `path`. Universe is drawn after the edit that opens it,
 * so this looks again each frame, for about half a second, and then leaves the page where it is.
 * It stops when the editor leaves the page: another may show a problem at the same path.
 */
function useShowProblem() {
  const frame = useRef(0);
  useEffect(() => () => window.cancelAnimationFrame(frame.current), []);
  return function showProblem(path: string, framesLeft = 30) {
    window.cancelAnimationFrame(frame.current);
    frame.current = window.requestAnimationFrame(() => {
      const problem = [...document.querySelectorAll<HTMLElement>("[data-diagnostic-path]")].find(
        (each) => each.dataset.diagnosticPath === path
      );
      if (problem) problem.scrollIntoView({ block: "center" });
      else if (framesLeft > 1) showProblem(path, framesLeft - 1);
    });
  };
}

/**
 * The last field a pick added to Universe, and every edit of the strategy: `onChange` here is the
 * one the slot editors call, so that a pick reaches the draft as one edit in two places.
 */
export function useFieldPicksState({
  doc,
  onChange,
  diagnostics,
  saves,
  onGoToUniverse,
}: {
  doc: V3Document;
  onChange: (doc: V3Document) => void;
  diagnostics: V3Diagnostic[];
  /** How many times the draft was saved; a save takes the notice away. */
  saves: number;
  /** Opens Universe; `problemPath` is the problem about to be shown there, when there is one. */
  onGoToUniverse: (problemPath?: string) => void;
}): { picks: UniverseFieldPicks; onChange: (doc: V3Document) => void } {
  const learn = useLearn();
  const showProblem = useShowProblem();
  const [last, setLast] = useState<LastPick | null>(null);
  const [savesSeen, setSavesSeen] = useState(saves);
  const adding = useRef<(Omit<AddedField, "readers" | "uses"> & { title: string }) | null>(null);

  // Once Undo would do more than undo the pick, the notice is gone for good, also if the edit is taken back.
  const holds = last && saves === savesSeen && (last.undone ? isUndone(doc, last.added) : canUndoAdd(doc, last.added));
  if (last && !holds) setLast(null);
  if (saves !== savesSeen) setSavesSeen(saves);

  const change = (): FieldChange | null => {
    if (!last || !holds) return null;
    if (last.undone) return { kind: "removed", title: last.title };
    return { kind: "added", title: last.title, problem: problemOfAdded()?.message };
  };
  const problemOfAdded = () => last && diagnosticsUnder(diagnostics, `universe.query.fields.${last.added.name}`)[0];
  const shown = change();

  return {
    onChange: (next) => {
      const pick = adding.current;
      const returned = pick && returnField(next, pick);
      if (returned) setLast({ added: returned.added, title: pick.title, undone: false });
      onChange(returned ? returned.doc : next);
    },
    picks: {
      doc,
      last: last && shown ? { path: last.added.path, change: shown } : null,
      firstTime: learn ? !learn.addFieldSeen : true,
      add: ({ path, field, before }, edit) => {
        adding.current = { path, name: field.name, before, title: field.title };
        edit();
        adding.current = null;
        learn?.markAddFieldSeen();
      },
      undo: () => {
        const next = last && undoAdd(doc, last.added);
        if (!next) return;
        setLast({ ...last, undone: true });
        onChange(next);
        focusField(last.added.path);
      },
      goToUniverse: () => {
        const problem = shown?.kind === "added" ? problemOfAdded() : undefined;
        onGoToUniverse(problem?.path);
        if (problem) showProblem(problem.path);
      },
    },
  };
}

/**
 * The notice of a pick made in the expression at `at`. The nearest condition of a list shows it,
 * so an open expression leaves one made inside a condition to that condition.
 */
export function PickNotice({ at, closed = false }: { at: string | undefined; closed?: boolean }) {
  const picks = useUniverseFieldPicks();
  if (!picks || !at || !readsUniverse(picks.doc, at)) return null;
  const path = picks.last?.path ?? "";
  const mine = isInside(path, at) && (closed || !path.slice(at.length).includes(".items["));
  return (
    <FieldNotice change={mine ? picks.last!.change : null} onUndo={picks.undo} onGoToUniverse={picks.goToUniverse} />
  );
}
