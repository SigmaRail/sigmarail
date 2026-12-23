import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigationType } from "react-router-dom";
import { UnsavedDraftDialog, type UnsavedDraftQuestion } from "./UnsavedDraftDialog";
import type { V3Document } from "./v3Document";

/** What the person said about the draft in the way: "none" when there was no draft to ask about. */
export type DraftAnswer = "none" | "discard" | "use";
/** What would take the draft's place. */
type Beginning = { from: "copy" | "blank" } | { from: "screen"; screenName: string };

type Asked = {
  question: UnsavedDraftQuestion;
  onDiscard: () => void;
  /** "Keep my draft" and Escape. Without it, keeping only closes the question. */
  onKeep?: () => void;
  /** For a screen: put it in the draft. */
  onUseScreen?: () => void;
};

/**
 * The question before a never-saved draft is replaced (#1359), for each place that can replace one.
 * The caller reads the draft first and changes nothing until an answer's callback runs.
 */
export function useUnsavedDraftQuestion(): {
  askAboutDraft: (asked: Asked) => void;
  /**
   * The one check every way of beginning goes through (#431): `then` runs at once when no draft is
   * in hand, or with the person's answer when they agree to discard it or, for a screen, to put the
   * screen in it. "Keep my draft" runs nothing. `draft` is the draft in hand, stored or not.
   */
  beforeReplacing: (draft: { doc: V3Document } | null, by: Beginning, then: (answer: DraftAnswer) => void) => void;
  dropDraftQuestion: () => void;
  draftQuestion: ReactNode;
} {
  const [asked, setAsked] = useState<Asked | null>(null);
  const dropDraftQuestion = useCallback(() => setAsked(null), []);

  // The browser's Back leaves the page that asked, and its question with it.
  const { pathname, search } = useLocation();
  useEffect(() => setAsked(null), [pathname]);
  // Between addresses that differ only in the query, only Back and Forward leave: the page itself
  // rewrites its query (`?new=blank`, `slot`) while a question is open.
  const navigationType = useNavigationType();
  const wentBack = useRef(false);
  wentBack.current = navigationType === "POP";
  useEffect(() => {
    if (wentBack.current) setAsked(null);
  }, [search]);

  const answer = (then?: () => void) => () => {
    setAsked(null);
    then?.();
  };
  const draftQuestion = asked ? (
    <UnsavedDraftDialog
      question={asked.question}
      onKeep={answer(asked.onKeep)}
      onDiscard={answer(asked.onDiscard)}
      onUseScreen={answer(asked.onUseScreen)}
    />
  ) : null;
  const beforeReplacing = useCallback(
    (draft: { doc: V3Document } | null, by: Beginning, then: (answer: DraftAnswer) => void) => {
      if (!draft) then("none");
      else
        setAsked({
          question: { ...by, draftName: draft.doc.name },
          onDiscard: () => then("discard"),
          ...(by.from === "screen" ? { onUseScreen: () => then("use") } : {}),
        });
    },
    [],
  );
  return { askAboutDraft: setAsked, beforeReplacing, dropDraftQuestion, draftQuestion };
}
