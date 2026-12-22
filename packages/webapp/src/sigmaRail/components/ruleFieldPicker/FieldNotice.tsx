import { Button } from "@sb/webapp-core/components/ui/button";
import { cn } from "@sb/webapp-core/lib/utils";

/** A link button in a line of text: tall and wide enough to tap without spreading the lines. */
export const LINK_IN_LINE =
  "-my-2 h-auto min-h-8 justify-start p-0 text-[13px] font-semibold underline underline-offset-2 max-lg:-my-3 max-lg:min-h-11 max-lg:min-w-11";

export type FieldChange =
  /** `problem` is Check's served message when the added field can't be used as Universe stands. */
  { kind: "added"; title: string; problem?: string } | { kind: "removed"; title: string };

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
    <div className={cn(text && "border-l-4 border-l-amber-700 pl-2 text-[13px] text-ink dark:border-l-amber-400")}>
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
      <div className="flex flex-wrap items-center gap-x-1.5">
        <span role="status" className={cn("min-w-0 [overflow-wrap:anywhere]", text && "py-1")}>
          {text}
        </span>
        {added ? (
          <Button
            type="button"
            variant="link"
            className={LINK_IN_LINE}
            aria-label={`Undo adding ${added.title} to Universe`}
            onClick={onUndo}
          >
            Undo
          </Button>
        ) : null}
      </div>
      <FieldProblem live text={added?.problem} onGoToUniverse={onGoToUniverse} />
    </div>
  );
}
