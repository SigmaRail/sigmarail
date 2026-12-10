import type { V3Expr, V3FieldMeta } from "./v3Document";

/**
 * The served words for a field (#864, ADR 0082): its title as the label, its unit and one-line
 * summary beside the value, its meaning on hover. A server that sends none falls back to the key.
 */
export function fieldTitle(field: Pick<V3FieldMeta, "name" | "title"> | undefined, fallback = ""): string {
  return field?.title || field?.name || fallback;
}

/** A choice's served title: "Scale down" for scale, "At the close" for close. */
export function valueTitle(field: Pick<V3FieldMeta, "value_text"> | undefined, value: unknown): string {
  return field?.value_text?.find((t) => t.value === String(value))?.title || String(value);
}

/** A choice's served meaning, for hover. */
export function valueMeaning(field: Pick<V3FieldMeta, "value_text"> | undefined, value: unknown): string | undefined {
  return field?.value_text?.find((t) => t.value === String(value))?.meaning;
}

/**
 * "= 25% of equity" beside a stored 0.25 when the field is served with display
 * percent_of_equity (#864). The document keeps 0.25; only plain numbers are read.
 */
export function percentOfEquity(field: Pick<V3FieldMeta, "display"> | undefined, value: V3Expr | null | undefined): string | null {
  if (field?.display !== "percent_of_equity" || !value || value.type !== "lit") return null;
  const n = (value as { value?: unknown }).value;
  if (typeof n !== "number" || !Number.isFinite(n)) return null;
  const pct = Math.round(n * 10000) / 100;
  return `= ${pct}% of equity`;
}

/** The unit and summary beside a field's value; nothing when the server sent neither. */
export function FieldHint({
  field,
  value,
  testId,
}: {
  field: V3FieldMeta | undefined;
  value?: V3Expr | null;
  testId?: string;
}) {
  const percent = percentOfEquity(field, value);
  const unit = field?.unit_text;
  if (!percent && !unit && !field?.summary) return null;
  return (
    <span data-testid={testId} className="inline-flex min-w-0 flex-wrap items-baseline gap-x-2 text-[11px] text-ink-muted" title={field?.meaning}>
      {percent ? <span data-testid="field-percent" className="font-medium text-ink">{percent}</span> : null}
      {unit ? <span>{unit}</span> : null}
      {field?.summary ? <span className="basis-full">{field.summary}</span> : null}
    </span>
  );
}
