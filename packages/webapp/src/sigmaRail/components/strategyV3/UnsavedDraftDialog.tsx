import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@sb/webapp-core/components/ui/alert-dialog";
import { Button, buttonVariants } from "@sb/webapp-core/components/ui/button";
import { cn } from "@sb/webapp-core/lib/utils";
import { useRef } from "react";

/** What would take the draft's place, and the name the draft has, if any. */
export type UnsavedDraftQuestion = { draftName?: string | null } & (
  | { from: "example" }
  | { from: "blank" }
  | { from: "copy" }
  | { from: "screen"; screenName: string }
);

interface UnsavedDraftDialogProps {
  question: UnsavedDraftQuestion;
  /** "Keep my draft" and Escape. */
  onKeep: () => void;
  onDiscard: () => void;
  /** Only offered for a screen. */
  onUseScreen?: () => void;
}

const DISCARD_LABEL = {
  example: "Discard it and open the example",
  blank: "Discard it and start blank",
  copy: "Discard it and copy the example",
  screen: "Discard it and start a new one",
};

function consequence(question: UnsavedDraftQuestion): string {
  switch (question.from) {
    case "example":
      return "Opening the worked example discards it, and it can't be brought back.";
    case "blank":
      return "Starting a blank strategy discards it, and it can't be brought back.";
    case "copy":
      return "Copying this example discards it, and it can't be brought back.";
    case "screen":
      return `You can put the screen "${question.screenName}" in its Universe, or discard the draft and start a new one.`;
  }
}

// Long labels wrap rather than widen the question; below 1024px each button is a 44px touch target.
const CHOICE = "h-auto min-h-11 whitespace-normal lg:min-h-10";

/**
 * The question before a never-saved draft is replaced (#1359). It is open while it is mounted, and
 * gives focus back to the button that asked when it goes, if that button is still on the page.
 */
export function UnsavedDraftDialog({ question, onKeep, onDiscard, onUseScreen }: UnsavedDraftDialogProps) {
  const askedFrom = useRef<HTMLElement | null>(null);
  const draftName = question.draftName?.trim() || "Untitled strategy";

  return (
    <AlertDialog open onOpenChange={(open) => !open && onKeep()}>
      <AlertDialogContent
        className="max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] overflow-y-auto rounded-lg text-foreground sm:max-w-2xl"
        onOpenAutoFocus={() => {
          askedFrom.current = document.activeElement as HTMLElement | null;
        }}
        // Radix returns focus only to its own trigger, and the buttons that ask aren't one.
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          const from = askedFrom.current;
          if (from?.isConnected && from !== document.body) from.focus();
        }}
      >
        <AlertDialogHeader className="min-w-0">
          <AlertDialogTitle>You have an unsaved draft</AlertDialogTitle>
          <AlertDialogDescription className="[overflow-wrap:anywhere]">
            {`"${draftName}" isn't saved. ${consequence(question)}`}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter className="flex-col sm:flex-wrap sm:gap-2 sm:space-x-0">
          {/* The safe choice is the filled one. */}
          <AlertDialogCancel className={cn(buttonVariants(), CHOICE, "mt-0 hover:text-primary-foreground")}>
            Keep my draft
          </AlertDialogCancel>
          {question.from === "screen" ? (
            <Button type="button" variant="outline" className={CHOICE} onClick={onUseScreen}>
              Use the screen in this draft
            </Button>
          ) : null}
          <Button type="button" variant="outline" className={CHOICE} onClick={onDiscard}>
            {DISCARD_LABEL[question.from]}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
