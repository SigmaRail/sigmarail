import { cn } from "@sb/webapp-core/lib/utils";

import { TextButton } from "./TextButton";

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
          <TextButton onClick={onGoToUniverse}>Go to Universe</TextButton>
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
          <TextButton aria-label={`Undo adding ${added.title} to Universe`} onClick={onUndo}>
            Undo
          </TextButton>
        ) : null}
      </div>
      <FieldProblem live text={added?.problem} onGoToUniverse={onGoToUniverse} />
    </div>
  );
}
