import { Button } from "@sb/webapp-core/components/ui/button";
import { cn } from "@sb/webapp-core/lib/utils";

/** A link button in a line of text: tall and wide enough to tap without spreading the lines. */
export const LINK_IN_LINE =
  "-my-2 h-auto min-h-8 justify-start p-0 text-[13px] font-semibold underline underline-offset-2 max-[1024px]:-my-3 max-[1024px]:min-h-11 max-[1024px]:min-w-11";

export type FieldChange =
  /** `problem` is Check's served message when the added field can't be used as Universe stands. */
  { kind: "added"; title: string; problem?: string } | { kind: "removed"; title: string };

/** What an edit did, with the button that takes it back. */
export function UndoLine({
  text,
  undoLabel,
  onUndo,
  className,
  testId,
}: {
  text: string | null;
  /** Says what the button undoes, where the line alone doesn't tell a screen reader. */
  undoLabel?: string;
  /** Left out when there is nothing to undo. */
  onUndo?: () => void;
  className?: string;
  testId?: string;
}) {
  return (
    <div data-testid={testId} className={cn("flex flex-wrap items-center gap-x-1.5 text-[13px] text-ink", className)}>
      <span role="status" className={cn("min-w-0 [overflow-wrap:anywhere]", text && "py-1")}>
        {text}
      </span>
      {onUndo ? (
        // On a narrow page its 44 px keep their own space, clear of the controls around the line (#1396).
        <Button type="button" variant="link" className={cn(LINK_IN_LINE, "max-[1024px]:my-0")} aria-label={undoLabel} onClick={onUndo}>
          Undo
        </Button>
      ) : null}
    </div>
  );
}

/**
 * The one look of a problem with the query, at the field it is about and at each place that
 * waits for it to be fixed (#1385): normal text beside an amber bar.
 */
export const PROBLEM_LOOK = "border-l-4 border-l-amber-700 pl-2 text-left text-[13px] font-normal text-ink dark:border-l-amber-400";

/** One of Check's problems at the thing it is about, in Check's own words. */
export function FieldProblem({
  text,
  onGoToUniverse,
  live = false,
}: {
  text?: string;
  onGoToUniverse?: () => void;
  live?: boolean;
}) {
  return (
    <div className={cn(text && PROBLEM_LOOK)}>
      <span role={live ? "status" : undefined}>{text}</span>
      {text && onGoToUniverse ? (
        <>
          {" "}
          <Button type="button" variant="link" className={LINK_IN_LINE} onClick={onGoToUniverse}>
            Go to Universe
          </Button>
        </>
      ) : null}
    </div>
  );
}

/**
 * What a pick changed in Universe, under the condition it was made in. Render it with a null
 * change too: a screen reader only announces text that appears in a line already on the page.
 */
export function FieldNotice({
  change,
  onUndo,
  onGoToUniverse,
}: {
  change: FieldChange | null;
  onUndo: () => void;
  onGoToUniverse: () => void;
}) {
  const added = change?.kind === "added" ? change : null;
  const text = added
    ? `Added ${added.title} to Universe.`
    : change
      ? `Removed ${change.title} from Universe. This rule is back as it was.`
      : null;
  return (
    <div className={cn("text-[13px] text-ink", change && "mt-2.5 rounded px-2.5 py-1", added && "bg-accent-soft")}>
      <UndoLine
        text={text}
        undoLabel={added ? `Undo adding ${added.title} to Universe` : undefined}
        onUndo={added ? onUndo : undefined}
      />
      <FieldProblem live text={added?.problem} onGoToUniverse={onGoToUniverse} />
    </div>
  );
}
