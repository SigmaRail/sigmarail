/**
 * The Expression editor dialog for a version 3 condition (ADR 0107 rule 7, #1095).
 *
 * The condition is edited as the Spec's text. Opening asks the server to print the stored node;
 * each pause in typing asks it to parse and check the text at the condition's place, and the
 * dialog shows the result type and the diagnostics, each with the part of the text it names.
 * Studio holds no parser or printer (rule 6).
 *
 *   state             event                        next              the person sees
 *   opening           print answers, writable      editing           the text, then its check
 *   opening           print answers, not writable  read-only         the sentence and the reason; Close
 *   opening           print fails                  open-failed       why, and Retry
 *   editing           typing pauses                checking          "Checking…"
 *   checking          parse answers                editing           result type or diagnostics
 *   checking          parse fails or reads nothing check-failed      why, and Retry; Save off
 *   any               the opened text's check fails check-failed     why, and Retry, whatever the text; Save off
 *   suggestion chosen the server can't spell it    editing           why, and Retry; the text unchanged
 *   editing           Save (tree differs, clean)   closed            the node at this path replaced
 *   any               Cancel, Escape, backdrop     closed or asking  nothing written; asks first if the text changed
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
  parseExpression,
  printExpression,
  sameTree,
  type ExpressionDiagnostic,
  type ParsedExpression,
  type PrintedExpression,
} from "../../api/expressionText";
import { cn } from "../../lib/utils";
import type { V3Authoring, V3Document, V3Expr } from "./v3Document";

/** How long typing pauses before the text is checked. */
export const PARSE_DEBOUNCE_MS = 300;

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
  authoring: V3Authoring;
  /** Namespaces the place may read; their fields, and the document's params and defs, are offered as you type. */
  namespaces: string[];
  /** The condition's served sentence, shown when it opens read-only. */
  sentence?: ReactNode;
  onSave: (next: V3Expr) => void;
  onClose: () => void;
};

type Check =
  | { state: "idle" }
  | { state: "checking"; text: string }
  | { state: "done"; text: string; result: ParsedExpression }
  | { state: "failed"; text: string };

/** An answer with no tree and nothing said about why reads as no answer at all. */
const readsNothing = (result: ParsedExpression) => !result.tree && result.diagnostics.length === 0;

type Suggestion = {
  key: string;
  /** What is shown: the served title, or the name. */
  label: string;
  /** The exact name shown beside the title. */
  name: string;
  meaning?: string;
  /** Text to insert, or a row field whose spelling the server prints. */
  insert: { text: string } | { rowField: string };
};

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
  authoring,
  namespaces,
  sentence,
  onSave,
  onClose,
  closeRef,
}: V3ConditionDialogProps & { closeRef: { current: () => void } }) {
  const [printed, setPrinted] = useState<PrintedExpression | "loading" | "failed">(value ? "loading" : { writable: true, text: "", reason: null });
  const [printTry, setPrintTry] = useState(0);
  const [text, setText] = useState("");
  // The check of the text the dialog opened with: its tree is the one Save compares against.
  const [baseline, setBaseline] = useState<ParsedExpression | "failed" | null>(null);
  const [typedCheck, setCheck] = useState<Check>({ state: "idle" });
  const [checkTry, setCheckTry] = useState(0);
  const [baselineTry, setBaselineTry] = useState(0);
  // A suggestion the server couldn't spell, kept so Retry can insert it.
  const [unspelled, setUnspelled] = useState<Suggestion | null>(null);
  const [asking, setAsking] = useState(false);
  const [caret, setCaret] = useState(0);
  const [acIndex, setAcIndex] = useState(0);
  const [acClosed, setAcClosed] = useState(false);
  const textRef = useRef<HTMLTextAreaElement>(null);
  // The latest text, for work that finishes after a round trip.
  const latestText = useRef(text);
  latestText.current = text;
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
  // tree to compare. Retry asks again without touching what has been typed since.
  useEffect(() => {
    if (!value || !writable) return;
    const abort = new AbortController();
    setBaseline(null);
    parseExpression(opened, site, doc, abort.signal).then(
      (result) => !abort.signal.aborted && setBaseline(readsNothing(result) ? "failed" : result),
      () => !abort.signal.aborted && setBaseline("failed"),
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
          setCheck(readsNothing(result) ? { state: "failed", text } : { state: "done", text, result });
        },
        () => {
          if (!abort.signal.aborted) setCheck({ state: "failed", text });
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

  const check: Check =
    value && writable && text.trim() && text === opened
      ? baseline === null
        ? { state: "checking", text }
        : baseline === "failed"
          ? { state: "failed", text }
          : { state: "done", text, result: baseline }
      : typedCheck;
  const current = check.state === "done" && check.text === text ? check.result : null;
  const diagnostics = current?.diagnostics ?? [];
  const changed = text !== opened;
  // Without the opened text's check Save can't turn on, whatever is typed, so that failure shows throughout.
  const baselineFailed = Boolean(value) && baseline === "failed";
  const checkFailed = check.state === "failed" || (baselineFailed && check.state !== "checking");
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
          typeof baseline === "object" &&
          baseline?.tree &&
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

  // Autocomplete from the served authoring data and the document's own params and defs (rule 6).
  const token = tokenAt(text, caret);
  const word = token?.word ?? "";
  const suggestions = useMemo(
    () => (word ? suggestionsFor(word, authoring, doc, namespaces) : []),
    [word, authoring, doc, namespaces],
  );
  const acOpen = !acClosed && suggestions.length > 0;
  const highlighted = acOpen ? suggestions[Math.min(acIndex, suggestions.length - 1)] : undefined;

  const insert = useCallback(
    async (s: Suggestion) => {
      if (!token) return;
      const before = text;
      setUnspelled(null);
      let word: string;
      if ("text" in s.insert) {
        word = s.insert.text;
      } else {
        // The server writes a row field with its source table's prefix (ADR 0107 rule 9).
        const answer = await printExpression({ type: "ref", ns: "row", field: s.insert.rowField }).catch(() => null);
        // Typing during the round trip wins: the suggestion was for text that is gone.
        if (latestText.current !== before) return;
        if (!answer?.writable || !answer.text) {
          setUnspelled(s);
          return;
        }
        word = answer.text;
      }
      const next = text.slice(0, token.start) + word + text.slice(token.end);
      const at = token.start + word.length;
      setText(next);
      setCaret(at);
      setAcClosed(true);
      window.requestAnimationFrame(() => {
        textRef.current?.focus();
        textRef.current?.setSelectionRange(at, at);
      });
    },
    [text, token],
  );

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
        void insert(highlighted);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      // A condition is one line: Enter saves when Save is on.
      event.preventDefault();
      save();
    }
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
      onEscapeKeyDown={(event) => {
        event.preventDefault();
        if (acOpen) setAcClosed(true);
        else if (asking) setAsking(false);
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

      {printed === "loading" ? (
        <p data-testid="condition-opening" className="text-[12px] text-ink-muted">Checking…</p>
      ) : printed === "failed" ? (
        <p role="alert" className="text-[12px] text-warn">
          Couldn't open this condition as text because the server didn't answer.{" "}
          <button type="button" className="text-accent hover:underline" onClick={() => setPrintTry((n) => n + 1)}>
            Retry
          </button>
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
          <div className="relative">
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
              className="w-full resize-y rounded border border-line bg-surface px-2 py-1.5 font-mono text-[12px] text-ink focus:outline-none focus:ring-1 focus:ring-accent"
              onChange={(event) => {
                setText(event.target.value);
                setUnspelled(null);
                setCaret(event.target.selectionStart ?? event.target.value.length);
                setAcClosed(false);
                setAcIndex(0);
              }}
              onSelect={(event) => setCaret(event.currentTarget.selectionStart ?? 0)}
              onKeyDown={onKeyDown}
            />
            {acOpen ? (
              <ul
                id="v3-condition-suggestions"
                role="listbox"
                aria-label="Suggestions"
                className="absolute left-0 right-0 z-10 mt-0.5 max-h-56 overflow-y-auto rounded border border-line bg-surface text-[12px] shadow"
              >
                {suggestions.map((s, i) => (
                  <li
                    key={s.key}
                    role="option"
                    aria-selected={s === highlighted}
                    className={cn("flex cursor-pointer items-baseline gap-2 px-2 py-1", s === highlighted && "bg-accent-soft")}
                    onMouseDown={(event) => {
                      event.preventDefault();
                      setAcIndex(i);
                      void insert(s);
                    }}
                  >
                    <span className="min-w-0 flex-1 truncate text-ink">{s.label}</span>
                    {s.label !== s.name ? <span className="shrink-0 font-mono text-[11px] text-ink-muted">{s.name}</span> : null}
                  </li>
                ))}
                {highlighted?.meaning ? (
                  <li role="presentation" data-testid="suggestion-meaning" className="border-t border-line px-2 py-1 text-[11px] text-ink-muted">
                    {highlighted.meaning}
                  </li>
                ) : null}
              </ul>
            ) : null}
          </div>
          <div id="v3-condition-check" aria-live="polite" className="text-[12px]">
            {unspelled ? (
              <p role="alert" data-testid="condition-insert-failed" className="text-warn">
                Couldn't check this condition because the server didn't answer.{" "}
                <button type="button" className="text-accent hover:underline" onClick={() => void insert(unspelled)}>
                  Retry
                </button>
              </p>
            ) : check.state === "checking" ? (
              <p data-testid="condition-checking" className="text-ink-muted">Checking…</p>
            ) : checkFailed ? (
              <p role="alert" className="text-warn">
                Couldn't check this condition because the server didn't answer.{" "}
                <button type="button" className="text-accent hover:underline" onClick={retryCheck}>
                  Retry
                </button>
              </p>
            ) : current && diagnostics.length ? (
              <ul role="alert" data-testid="condition-diagnostics" className="space-y-1 rounded border border-warn/30 bg-warn-soft px-2 py-1.5 text-[11px] text-warn">
                {diagnostics.map((d, i) => (
                  <li key={`${d.code}-${i}`} data-diagnostic-path={d.path}>
                    <span>{d.message}</span>
                    {d.span ? (
                      <button
                        type="button"
                        data-testid="diagnostic-span"
                        className="ml-1 font-mono text-ink hover:underline"
                        onClick={() => selectSpan(d)}
                      >
                        {spanExcerpt(text, d.span)}
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : current?.result_type ? (
              <p data-testid="condition-result-type" className="text-ink-muted">
                {RESULT_WORDS[current.result_type] ?? null}
              </p>
            ) : null}
          </div>
        </div>
      )}

      {asking ? (
        <div role="alertdialog" aria-label="Discard your changes?" className="flex flex-wrap items-center gap-2 rounded border border-line px-2 py-1.5 text-[12px]">
          <span className="flex-1 text-ink">Discard your changes?</span>
          <Button type="button" variant="outline" size="sm" onClick={() => setAsking(false)}>
            Keep editing
          </Button>
          <Button type="button" variant="destructive" size="sm" onClick={onClose}>
            Discard
          </Button>
        </div>
      ) : null}

      <DialogFooter>
        {typeof printed === "object" && !printed.writable ? (
          <Button type="button" onClick={onClose}>Close</Button>
        ) : (
          <>
            <Button type="button" variant="outline" onClick={requestClose}>Cancel</Button>
            <Button type="button" disabled={!canSave} onClick={save}>Save condition</Button>
          </>
        )}
      </DialogFooter>
    </DialogContent>
  );
}

/** The word being typed at the caret: letters, digits, `_` and `.`; none inside a string or after a digit start. */
export function tokenAt(text: string, caret: number): { word: string; start: number; end: number } | null {
  let start = caret;
  while (start > 0 && /[A-Za-z0-9_.]/.test(text[start - 1]!)) start--;
  let end = caret;
  while (end < text.length && /[A-Za-z0-9_]/.test(text[end]!)) end++;
  const word = text.slice(start, caret);
  if (!word || /^[0-9.]/.test(word)) return null;
  // Inside a quoted string nothing is offered: an odd count of unescaped quotes before the word.
  const quotes = (text.slice(0, start).match(/(?<!\\)"/g) ?? []).length;
  if (quotes % 2 === 1) return null;
  return { word, start, end };
}

const MAX_SUGGESTIONS = 8;

/**
 * Fields of the place's namespaces, and the document's params and defs, matching the word typed.
 * `param.` and `def.` name the document's own; any other prefix before a dot (a row field's source
 * table, `px.`) searches the row fields by the rest.
 */
export function suggestionsFor(word: string, authoring: V3Authoring, doc: V3Document, namespaces: string[]): Suggestion[] {
  const dot = word.indexOf(".");
  const prefix = dot >= 0 ? word.slice(0, dot) : null;
  const rest = (dot >= 0 ? word.slice(dot + 1) : word).toLowerCase();
  const out: Suggestion[] = [];
  const named = (ns: "param" | "def", names: string[]) => {
    if (!namespaces.includes(ns) || (prefix !== null && prefix !== ns)) return;
    for (const name of names) {
      if (!name.toLowerCase().startsWith(rest) && !`${ns}.${name}`.startsWith(word)) continue;
      out.push({ key: `${ns}.${name}`, label: `${ns}.${name}`, name: `${ns}.${name}`, insert: { text: `${ns}.${name}` } });
    }
  };
  named("param", Object.keys(doc.params ?? {}));
  named("def", Object.keys(doc.defs ?? {}));
  for (const field of authoring.fields) {
    if (!namespaces.includes(field.ns) || field.ns === "param" || field.ns === "def") continue;
    if (field.ns === "row") {
      if (prefix === "param" || prefix === "def" || (prefix !== null && namespaces.includes(prefix) && prefix !== "row")) continue;
    } else if (prefix !== field.ns) continue;
    const name = field.name.toLowerCase();
    const title = (field.title ?? "").toLowerCase();
    if (!name.startsWith(rest) && !(rest.length >= 2 && (name.includes(rest) || title.includes(rest)))) continue;
    out.push({
      key: `${field.ns}.${field.name}`,
      label: field.title ?? field.name,
      name: field.name,
      meaning: field.meaning,
      insert: field.ns === "row" ? { rowField: field.name } : { text: `${field.ns}.${field.name}` },
    });
  }
  // Names that start with the word come first; the sort keeps the served order otherwise.
  const starts = (s: Suggestion) => (s.name.toLowerCase().replace(/^(param|def)\./, "").startsWith(rest) ? 0 : 1);
  return out.sort((a, b) => starts(a) - starts(b)).slice(0, MAX_SUGGESTIONS);
}

/** The diagnosed part of the text with a little around it; an empty span marks the place. */
export function spanExcerpt(text: string, [start, end]: [number, number]): ReactNode {
  const before = text.slice(Math.max(0, start - 16), start);
  const part = text.slice(start, end);
  const after = text.slice(end, end + 16);
  return (
    <>
      {start > 16 ? "…" : ""}
      {before}
      <mark className="rounded-sm bg-warn/20 px-0.5 text-warn underline decoration-wavy">{part || "‸"}</mark>
      {after}
      {end + 16 < text.length ? "…" : ""}
    </>
  );
}
