/**
 * The Expression editor dialog for a version 3 condition (ADR 0107 rule 7, #1095).
 *
 * The condition is edited as the Spec's text. Opening asks the server to print the stored node;
 * each pause in typing asks it to parse and check the text at the condition's place, and the
 * dialog shows the result type and the served sentence, or the diagnostics, each with the part of
 * the text it names. Typing also asks the server for the word under the caret and the names it
 * could be, each with its exact spelling. Studio holds no parser, printer or spelling rules (rule 6).
 *
 *   state             event                         next              the person sees
 *   opening           print answers, writable       editing           the text, then its check
 *   opening           print answers, not writable   read-only         the sentence and the reason; Close
 *   opening           print fails                   open-failed       why, and Try again
 *   editing           typing pauses                 checking          "Checking…"
 *   checking          parse answers, clean          editing           result type and "Reads: <sentence>"
 *   checking          parse answers, diagnostics    editing           each message and its marked word
 *   checking          no answer in time, HTTP fails check-failed      "…the server didn't answer." Try again; Save off
 *   checking          GraphQL error                 check-failed      "…the server returned an error." Try again; Save off
 *   checking          empty or malformed answer     check-failed      "…the check came back empty." Try again; Save off
 *   any               the opened text's check fails check-failed      why, and Try again, whatever the text; Save off
 *   editing           complete answers with names   suggesting        the list; diagnostics on that word hidden
 *   suggesting        check faults only that word   suggesting        "Pick a name from the list, or keep typing."
 *   suggesting        a name chosen                 editing           its spelling in place of the word
 *   suggesting        a name with no spelling       editing           "Couldn't add that field…" Try again; text unchanged
 *   editing           Save (tree differs, clean)    closed            the node at this path replaced
 *   any               Cancel, Escape, backdrop      closed or asking  nothing written; asks first if the text changed
 *   asking            Keep editing                  editing           the text box focused again
 *
 * Save is on only when the text parses, with no diagnostics, to a tree different from the one
 * the dialog opened with. An unchanged or whitespace-only edit therefore writes nothing, and the
 * document stays byte-identical.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@sb/webapp-core/components/ui/dialog";
import {
  canonicalTree,
  completeExpression,
  failureKind,
  parseExpression,
  printExpression,
  sameTree,
  type CompletedExpression,
  type ExpressionDiagnostic,
  type ExpressionFailure,
  type ParsedExpression,
  type PrintedExpression,
  type ServedSuggestion,
  type TextSpan,
} from "../../api/expressionText";
import { cn } from "../../lib/utils";
import { TryAgainButton } from "../TryAgainButton";
import { useFocusReturn } from "./focusReturn";
import { DescribedText } from "./V3ExprView";
import type { V3Document, V3Expr } from "./v3Document";

/** How long typing pauses before the text is checked. */
export const PARSE_DEBOUNCE_MS = 300;
/** How long typing pauses before the names for the word under the caret are asked. */
export const COMPLETE_DEBOUNCE_MS = 100;

const FAILURE_REASONS: Record<ExpressionFailure, string> = {
  network: "the server didn't answer",
  server_error: "the server returned an error",
  empty: "the check came back empty",
};

const RESULT_WORDS: Record<string, string> = {
  bool: "Result: true or false",
  number: "Result: a number",
  string: "Result: text",
};

export type V3ConditionDialogProps = {
  open: boolean;
  /** "Edit condition 2" or "New condition". */
  title: string;
  /** The stored condition; null for a new one. */
  value: V3Expr | null;
  /** The document place the text is checked at, e.g. `universe.query.where` (ADR 0107 rule 5). */
  site: string;
  doc: V3Document;
  /**
   * A condition written for this site, shown as the empty text box's example. The caller that names
   * the site names it too, so an example never uses a name the site can't read; none, no example.
   */
  example?: string;
  /** The condition's served sentence, shown when it opens read-only. */
  sentence?: ReactNode;
  onSave: (next: V3Expr) => void;
  onClose: () => void;
};

type Check =
  | { state: "idle" }
  | { state: "checking"; text: string }
  | { state: "done"; text: string; result: ParsedExpression }
  | { state: "failed"; text: string; kind: ExpressionFailure };

/** An answer with no tree and nothing said about why reads as an empty check. */
const readsNothing = (result: ParsedExpression) => !result.tree && result.diagnostics.length === 0;

/** The names offered for the text and caret they were asked for. */
type Offered = { text: string; caret: number; answer: CompletedExpression };

export function V3ConditionDialog(props: V3ConditionDialogProps) {
  // The close button asks the body, which knows whether the text changed.
  const closeRef = useRef<() => void>(props.onClose);
  return (
    <Dialog open={props.open} onOpenChange={(open) => !open && closeRef.current()}>
      {/* A fresh body each time it opens, so nothing from the last condition stays. */}
      {props.open ? <ConditionBody {...props} closeRef={closeRef} /> : null}
    </Dialog>
  );
}

function ConditionBody({
  title,
  value,
  site,
  doc,
  example,
  sentence,
  onSave,
  onClose,
  closeRef,
}: V3ConditionDialogProps & { closeRef: { current: () => void } }) {
  const [printed, setPrinted] = useState<PrintedExpression | "loading" | "failed">(value ? "loading" : { writable: true, text: "", reason: null });
  const [printTry, setPrintTry] = useState(0);
  const [text, setText] = useState("");
  // The check of the text the dialog opened with: its tree is the one Save compares against.
  const [baseline, setBaseline] = useState<ParsedExpression | { failed: ExpressionFailure } | null>(null);
  const [typedCheck, setCheck] = useState<Check>({ state: "idle" });
  const [checkTry, setCheckTry] = useState(0);
  const [baselineTry, setBaselineTry] = useState(0);
  // A suggestion the server didn't spell, kept so Try again can ask again and insert it.
  const [unspelled, setUnspelled] = useState<ServedSuggestion | null>(null);
  const [asking, setAsking] = useState(false);
  const [caret, setCaret] = useState(0);
  // What was typed and where the caret stood: each change asks for the names under the caret.
  const [typed, setTyped] = useState<{ text: string; caret: number } | null>(null);
  const [offered, setOffered] = useState<Offered | null>(null);
  const [acIndex, setAcIndex] = useState(0);
  const [acClosed, setAcClosed] = useState(false);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const highlightedRef = useRef<HTMLLIElement>(null);
  const focusReturn = useFocusReturn();
  // The latest text, for work that finishes after a round trip.
  const latestText = useRef(text);
  latestText.current = text;
  const latestCaret = useRef(caret);
  latestCaret.current = caret;
  // Try again for an unspelled name, stopped when it is retried again, the text changes or the dialog closes.
  const retryAbort = useRef<AbortController | null>(null);
  useEffect(() => () => retryAbort.current?.abort(), []);
  // The stored condition by content: a new object for the same condition does not reopen it.
  const valueKey = useMemo(() => (value ? canonicalTree(value) : ""), [value]);
  const opened = typeof printed === "object" ? printed.text ?? "" : "";
  const writable = typeof printed === "object" && printed.writable;

  // Opening prints the stored node (rule 7); a new condition starts empty.
  useEffect(() => {
    if (!value) return;
    const abort = new AbortController();
    setPrinted("loading");
    printExpression(value, abort.signal).then(
      (answer) => {
        if (abort.signal.aborted) return;
        setPrinted(answer);
        if (answer.writable) setText(answer.text ?? "");
      },
      () => {
        if (!abort.signal.aborted) setPrinted("failed");
      },
    );
    return () => abort.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [valueKey, printTry]);

  // The opened text is checked at once and not cancelled by typing, so Save always has the opened
  // tree to compare. Try again asks again without touching what has been typed since.
  useEffect(() => {
    if (!value || !writable) return;
    const abort = new AbortController();
    setBaseline(null);
    parseExpression(opened, site, doc, abort.signal).then(
      (result) => !abort.signal.aborted && setBaseline(readsNothing(result) ? { failed: "empty" } : result),
      (error) => !abort.signal.aborted && setBaseline({ failed: failureKind(error) }),
    );
    return () => abort.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [printed, baselineTry]);

  // Typing pauses, then the text is checked at its place. Only the newest answer counts.
  useEffect(() => {
    if (!writable) return;
    if (!text.trim()) {
      setCheck({ state: "idle" });
      return;
    }
    // The opened text's own check is the baseline, asked once when the dialog opens.
    if (value && text === opened) return;
    const abort = new AbortController();
    setCheck({ state: "checking", text });
    const timer = window.setTimeout(() => {
      parseExpression(text, site, doc, abort.signal).then(
        (result) => {
          if (abort.signal.aborted) return;
          setCheck(readsNothing(result) ? { state: "failed", text, kind: "empty" } : { state: "done", text, result });
        },
        (error) => {
          if (!abort.signal.aborted) setCheck({ state: "failed", text, kind: failureKind(error) });
        },
      );
    }, PARSE_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      abort.abort();
    };
    // `doc` is read at the moment of the check; a document change while the dialog is open does not re-check.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, writable, opened, site, checkTry]);

  // Each change asks the server for the word under the caret and the names it could be (rule 6).
  // Only the newest answer counts; a failed ask offers nothing, and the check line still reports.
  useEffect(() => {
    if (!typed || !typed.text.trim()) return;
    const abort = new AbortController();
    const timer = window.setTimeout(() => {
      completeExpression(typed.text, typed.caret, site, doc, abort.signal).then(
        (answer) => !abort.signal.aborted && setOffered({ ...typed, answer }),
        () => undefined,
      );
    }, COMPLETE_DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      abort.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typed, site]);

  const check: Check =
    value && writable && text.trim() && text === opened
      ? baseline === null
        ? { state: "checking", text }
        : "failed" in baseline
          ? { state: "failed", text, kind: baseline.failed }
          : { state: "done", text, result: baseline }
      : typedCheck;
  const current = check.state === "done" && check.text === text ? check.result : null;
  const diagnostics = current?.diagnostics ?? [];
  const changed = text !== opened;
  // Without the opened text's check Save can't turn on, whatever is typed, so that failure shows throughout.
  const baselineFailure = value && baseline && "failed" in baseline ? baseline.failed : null;
  const baselineFailed = baselineFailure !== null;
  const checkFailed = check.state === "failed" || (baselineFailed && check.state !== "checking");
  const failure: ExpressionFailure = check.state === "failed" ? check.kind : (baselineFailure ?? "network");
  const retryCheck = () => {
    if (baselineFailed) setBaselineTry((n) => n + 1);
    if (check.state === "failed" && !(value && text === opened)) setCheckTry((n) => n + 1);
  };
  const canSave = Boolean(
    writable &&
      current?.tree &&
      diagnostics.length === 0 &&
      (value
        ? // Different from the tree the dialog opened with, and from the stored node itself.
          baseline !== null &&
          !("failed" in baseline) &&
          baseline.tree &&
          !sameTree(current.tree, baseline.tree) &&
          !sameTree(current.tree, value)
        : true),
  );

  const requestClose = () => {
    if (changed && writable) setAsking(true);
    else onClose();
  };
  closeRef.current = requestClose;

  const save = () => {
    if (!canSave || !current?.tree) return;
    onSave(current.tree);
  };

  // The names for the word under the caret, as the server offered them for this very text (rule 6).
  const here = offered && offered.text === text && offered.caret === caret ? offered.answer : null;
  const word: TextSpan | null = here?.word ?? null;
  const suggestions = here?.suggestions ?? [];
  const acOpen = !acClosed && word !== null && suggestions.length > 0;
  const highlighted = acOpen ? suggestions[Math.min(acIndex, suggestions.length - 1)] : undefined;
  // The arrow keys can move past what the list shows.
  useEffect(() => {
    highlightedRef.current?.scrollIntoView({ block: "nearest" });
  }, [highlighted]);
  // While the list is open for a word, a diagnostic about only that word waits: it is being typed.
  const shown = acOpen
    ? diagnostics.filter((d) => !(d.span && d.span[1] > d.span[0] && d.span[0] >= word[0] && d.span[1] <= word[1]))
    : diagnostics;

  const insert = useCallback(
    (s: ServedSuggestion) => {
      if (!word) return;
      setUnspelled(null);
      if (typeof s.text !== "string" || !s.text) {
        setUnspelled(s);
        return;
      }
      const next = text.slice(0, word[0]) + s.text + text.slice(word[1]);
      const at = word[0] + s.text.length;
      setText(next);
      setCaret(at);
      setAcClosed(true);
      window.requestAnimationFrame(() => {
        textRef.current?.focus();
        textRef.current?.setSelectionRange(at, at);
      });
    },
    [text, word],
  );

  // Try again asks for the names again and adds the same one once the server spells it.
  const retryInsert = (s: ServedSuggestion) => {
    if (!offered) return;
    const asked = offered;
    retryAbort.current?.abort();
    const abort = new AbortController();
    retryAbort.current = abort;
    completeExpression(asked.text, asked.caret, site, doc, abort.signal).then(
      (answer) => {
        // Only for the text and caret it asked about, like the completion each change asks for.
        if (abort.signal.aborted || latestText.current !== asked.text || latestCaret.current !== asked.caret) return;
        setOffered({ ...asked, answer });
        const again = answer.suggestions.find((o) => o.ns === s.ns && o.name === s.name);
        if (again && typeof again.text === "string" && again.text && answer.word) {
          const next = asked.text.slice(0, answer.word[0]) + again.text + asked.text.slice(answer.word[1]);
          const at = answer.word[0] + again.text.length;
          setUnspelled(null);
          setText(next);
          setCaret(at);
          setAcClosed(true);
        }
      },
      () => undefined,
    );
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (acOpen) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        setAcIndex((i) => (i + step + suggestions.length) % suggestions.length);
        return;
      }
      if ((event.key === "Enter" || event.key === "Tab") && highlighted) {
        event.preventDefault();
        insert(highlighted);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      // A condition is one line: Enter saves when Save is on.
      event.preventDefault();
      save();
    }
  };

  const keepEditing = () => {
    setAsking(false);
    window.requestAnimationFrame(() => textRef.current?.focus());
  };

  const selectSpan = (d: ExpressionDiagnostic) => {
    if (!d.span) return;
    textRef.current?.focus();
    textRef.current?.setSelectionRange(d.span[0], d.span[1]);
  };

  return (
    <DialogContent
      size="lg"
      data-testid="v3-condition-dialog"
      // Its body scrolls, so Cancel and Save condition stay in view on a short screen (#1436).
      className="flex flex-col overflow-hidden"
      onOpenAutoFocus={focusReturn.onOpenAutoFocus}
      onCloseAutoFocus={focusReturn.onCloseAutoFocus}
      onEscapeKeyDown={(event) => {
        event.preventDefault();
        if (acOpen) setAcClosed(true);
        else if (asking) keepEditing();
        else requestClose();
      }}
      onPointerDownOutside={(event) => {
        event.preventDefault();
        requestClose();
      }}
      onInteractOutside={(event) => event.preventDefault()}
    >
      <DialogHeader>
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription className="sr-only">{title}</DialogDescription>
      </DialogHeader>

      <div data-testid="condition-body" className="-mx-1 min-h-0 overflow-y-auto overscroll-contain px-1">
        {printed === "loading" ? (
          <p data-testid="condition-opening" className="text-[12px] text-ink-muted">Checking…</p>
        ) : printed === "failed" ? (
          <p role="alert" className="text-[12px] text-ink">
            Couldn't open this condition as text because the server didn't answer.{" "}
            <TryAgainButton inText className="text-accent hover:underline" onClick={() => setPrintTry((n) => n + 1)} />
          </p>
        ) : !printed.writable ? (
          <div data-testid="condition-read-only" className="space-y-2 text-[12px]">
            <p className="text-ink-muted">This condition can't be edited as text.</p>
            {sentence ? <p className="text-ink">{sentence}</p> : null}
            <p data-testid="condition-read-only-reason" className="text-ink">{printed.reason}</p>
          </div>
        ) : (
          <div className="space-y-2">
            <label htmlFor="v3-condition-text" className="text-[11px] font-semibold text-ink-muted">
              Condition
            </label>
            <div>
              <textarea
                id="v3-condition-text"
                ref={textRef}
                data-testid="v3-condition-text"
                rows={3}
                spellCheck={false}
                autoComplete="off"
                aria-invalid={diagnostics.length > 0}
                aria-describedby="v3-condition-check"
                aria-autocomplete="list"
                aria-controls={acOpen ? "v3-condition-suggestions" : undefined}
                aria-expanded={acOpen}
                value={text}
                placeholder={example ? `For example: ${example}` : undefined}
                className="w-full resize-y rounded border border-line bg-surface px-2 py-1.5 font-mono text-[12px] text-ink focus:outline-none focus:ring-1 focus:ring-accent"
                onChange={(event) => {
                  const at = event.target.selectionStart ?? event.target.value.length;
                  setText(event.target.value);
                  retryAbort.current?.abort();
                  setUnspelled(null);
                  setCaret(at);
                  setTyped({ text: event.target.value, caret: at });
                  setAcClosed(false);
                  setAcIndex(0);
                }}
                onSelect={(event) => setCaret(event.currentTarget.selectionStart ?? 0)}
                onKeyDown={onKeyDown}
              />
              {acOpen ? (
                // In the dialog's own flow, so it is never clipped by the dialog's edge (#1130); a
                // long list scrolls inside its own height.
                <ul
                  id="v3-condition-suggestions"
                  role="listbox"
                  aria-label="Suggestions"
                  data-testid="condition-suggestions"
                  className={cn(
                    "mt-0.5 overflow-y-auto overscroll-contain rounded border border-line bg-surface text-[12px] shadow",
                    // About four names, leaving room for the meaning under them.
                    highlighted?.meaning ? "max-h-28" : "max-h-48",
                  )}
                >
                  {suggestions.map((s, i) => (
                    <li
                      key={`${s.ns}.${s.name}`}
                      role="option"
                      ref={s === highlighted ? highlightedRef : undefined}
                      aria-selected={s === highlighted}
                      className={cn("flex cursor-pointer items-baseline gap-2 px-2 py-1", s === highlighted && "bg-accent-soft")}
                      onMouseDown={(event) => {
                        event.preventDefault();
                        setAcIndex(i);
                        insert(s);
                      }}
                    >
                      <span className="min-w-0 flex-1 truncate text-ink">{s.title ?? s.text ?? s.name}</span>
                      {s.title && s.text ? <span className="shrink-0 font-mono text-[11px] text-ink-muted">{s.text}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : null}
              {highlighted?.meaning ? (
                <p data-testid="suggestion-meaning" className="mt-0.5 rounded border border-line px-2 py-1 text-[11px] text-ink-muted">
                  {highlighted.meaning}
                </p>
              ) : null}
            </div>
            <div id="v3-condition-check" aria-live="polite" className="text-[12px]">
              {unspelled ? (
                <p role="alert" data-testid="condition-insert-failed" className="text-ink">
                  Couldn't add that field because the server didn't say how to write it.{" "}
                  <TryAgainButton inText className="text-accent hover:underline" onClick={() => retryInsert(unspelled)} />
                </p>
              ) : check.state === "checking" ? (
                <p data-testid="condition-checking" className="text-ink-muted">Checking…</p>
              ) : checkFailed ? (
                <p role="alert" data-testid="condition-check-failed" className="text-ink">
                  Couldn't check this condition because {FAILURE_REASONS[failure]}.{" "}
                  <TryAgainButton inText className="text-accent hover:underline" onClick={retryCheck} />
                </p>
              ) : current && shown.length ? (
                // Ink on the dialog's own surface; the amber edge and underline are 5.0:1 on the light
                // surface (amber-700) and 11.9:1 on the dark one (amber-400).
                <ul
                  role="alert"
                  data-testid="condition-diagnostics"
                  className="space-y-1 rounded border border-line border-l-4 border-l-amber-700 bg-surface dark:border-l-amber-400 px-2 py-1.5 text-[12px] text-ink"
                >
                  {shown.map((d, i) => (
                    <li key={`${d.code}-${i}`} data-diagnostic-path={d.path}>
                      <DiagnosticMessage message={d.message} />
                      {d.span && d.span[1] > d.span[0] ? (
                        <button
                          type="button"
                          data-testid="diagnostic-span"
                          className="ml-1 font-mono text-ink hover:underline"
                          onClick={() => selectSpan(d)}
                        >
                          <mark className="bg-transparent text-ink underline decoration-amber-700 decoration-wavy dark:decoration-amber-400 underline-offset-2">
                            {text.slice(d.span[0], d.span[1])}
                          </mark>
                        </button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              ) : current && acOpen && diagnostics.length ? (
                // Every diagnostic is about the word in the list: the list is the next step.
                <p data-testid="condition-picking" className="text-ink-muted">
                  Pick a name from the list, or keep typing.
                </p>
              ) : current && !diagnostics.length && current.result_type ? (
                <>
                  <p data-testid="condition-result-type" className="text-ink-muted">
                    {RESULT_WORDS[current.result_type] ?? null}
                  </p>
                  {current.sentence ? (
                    <p data-testid="condition-sentence" className="text-ink">
                      Reads: <DescribedText text={current.sentence} params={doc.params} />
                    </p>
                  ) : null}
                </>
              ) : null}
            </div>
          </div>
        )}
      </div>

      {asking ? (
        <div role="alertdialog" aria-label="Discard your changes?" className="flex shrink-0 flex-wrap items-center gap-2 rounded border border-line px-2 py-1.5 text-[12px]">
          <span className="flex-1 text-ink">Discard your changes?</span>
          <Button type="button" variant="outline" size="sm" className="min-h-11" onClick={keepEditing}>
            Keep editing
          </Button>
          <Button type="button" variant="destructive" size="sm" className="min-h-11" onClick={onClose}>
            Discard
          </Button>
        </div>
      ) : null}

      <DialogFooter className="shrink-0">
        {typeof printed === "object" && !printed.writable ? (
          <Button type="button" className="min-h-11" onClick={onClose}>Close</Button>
        ) : (
          <>
            <Button type="button" variant="outline" className="min-h-11" onClick={requestClose}>Cancel</Button>
            <Button type="button" className="min-h-11" disabled={!canSave} onClick={save}>Save condition</Button>
          </>
        )}
      </DialogFooter>
    </DialogContent>
  );
}

/** A diagnostic's message, its back-quoted names set in code type without the quotes. */
export function DiagnosticMessage({ message }: { message: string }) {
  return (
    <span>
      {message.split("`").map((part, i) =>
        i % 2 === 1 ? (
          <code key={i} className="font-mono">
            {part}
          </code>
        ) : (
          part
        ),
      )}
    </span>
  );
}
