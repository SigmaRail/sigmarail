import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { UnsavedDraftDialog, type UnsavedDraftQuestion } from "./UnsavedDraftDialog";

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
  dropDraftQuestion: () => void;
  draftQuestion: ReactNode;
} {
  const [asked, setAsked] = useState<Asked | null>(null);
  const dropDraftQuestion = useCallback(() => setAsked(null), []);

  // The browser's Back leaves the page that asked, and its question with it.
  const { pathname } = useLocation();
  useEffect(() => setAsked(null), [pathname]);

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
  return { askAboutDraft: setAsked, dropDraftQuestion, draftQuestion };
}
