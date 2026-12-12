import { Button } from "@sb/webapp-core/components/ui/button";
import { describeItemKey, type V3MergeConflict, type V3Resolution } from "./v3Merge";
import type { V3FieldMeta } from "./v3Document";

/** One side of a conflict in a line: a rule's label, or the value itself. */
export function summarizeValue(value: unknown): string {
  if (value === null || value === undefined) return "deleted";
  if (typeof value === "object" && !Array.isArray(value)) {
    const label = (value as { label?: unknown }).label;
    if (typeof label === "string" && label) return `“${label}”`;
  }
  const text = JSON.stringify(value);
  return text.length > 80 ? `${text.slice(0, 77)}…` : text;
}

export type V3ConflictPanelProps = {
  conflicts: V3MergeConflict[];
  onResolve: (conflict: V3MergeConflict, choice: V3Resolution) => void;
  /** The served allocation fields, so an allocation conflict reads by its title (#1004). */
  allocationFields?: V3FieldMeta[];
};

/** Items both authors changed differently; saving waits until each is resolved (section 6.3). */
export function V3ConflictPanel({ conflicts, onResolve, allocationFields }: V3ConflictPanelProps) {
  if (conflicts.length === 0) return null;
  return (
    <section
      aria-label="Conflicts"
      className="space-y-2 rounded border border-warn/40 bg-warn-soft px-3 py-2 text-[12px] text-warn"
    >
      <p className="font-semibold">
        {conflicts.length === 1 ? "One change conflicts" : `${conflicts.length} changes conflict`} with a save made
        elsewhere. Choose a version for each before saving.
      </p>
      <ul className="space-y-1.5">
        {conflicts.map((conflict) => (
          <li
            key={conflict.key}
            data-conflict={conflict.key}
            className="flex flex-wrap items-center gap-2 rounded border border-line bg-surface px-2 py-1.5"
          >
            <span className="font-semibold">{describeItemKey(conflict.key, allocationFields)}</span>
            <span className="text-[11px] text-ink-muted">
              mine: {summarizeValue(conflict.mine)} · theirs: {summarizeValue(conflict.theirs)}
            </span>
            <span className="ml-auto flex gap-1.5">
              <Button type="button" size="sm" variant="outline" onClick={() => onResolve(conflict, "mine")}>
                Keep mine
              </Button>
              <Button type="button" size="sm" variant="outline" onClick={() => onResolve(conflict, "theirs")}>
                Take theirs
              </Button>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
