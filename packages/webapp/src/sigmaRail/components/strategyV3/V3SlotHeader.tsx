import { useState } from "react";
import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import { useLearn } from "../../learn/LearnProvider";
import type { V3Authoring, V3Document, V3SlotKey } from "./v3Document";

/** Returned field names shown before "and N more". */
const FIELDS_SHOWN = 8;

export type V3SlotHeaderProps = {
  slot: V3SlotKey;
  authoring: V3Authoring;
  doc: V3Document;
};

/**
 * What a slot decides, what its rules read, its actions and what no match means, then what
 * SigmaRail does on its own (ADR 0054 rule 1, ADR 0081, issue #656). Every word comes from the
 * Spec's served slot table and namespace text; Studio adds none of its own.
 */
export function V3SlotHeader({ slot, authoring, doc }: V3SlotHeaderProps) {
  const meta = authoring.slots.find((s) => s.slot === slot);
  if (!meta) return null;
  // The served action text (ADR 0082), as the field captions use; the raw docstring is for developers.
  const actionDocs = new Map(authoring.actions.map((a) => [a.type, a.meaning ?? a.title ?? undefined]));
  const nsText = new Map((authoring.namespaces ?? []).map((t) => [t.ns, t]));
  const fixed = meta.fixed ?? [];
  const stops = slot === "execution";
  const fields = Object.keys(doc.universe.query?.fields ?? {});
  const shown = fields.slice(0, FIELDS_SHOWN);
  const more = fields.length - shown.length;

  return (
    <header aria-label={`${slot} slot`} className="space-y-2 border-b border-line pb-3" data-testid="slot-header">
      <section aria-label="What this slot decides">
        {meta.question ? <p className="text-[13px] font-semibold text-ink">{meta.question}</p> : null}
        <p className="text-[11px] text-ink-muted">Rules run for {meta.decision_unit}.</p>
      </section>

      <section aria-label="What its rules can read" className="space-y-1">
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-[11px] font-semibold text-ink-muted">Rules can read</span>
          {meta.namespaces.map((ns) => (
            <Learnable key={ns} topic={`namespace:${ns}`}>
            <span
              data-ns={ns}
              title={nsText.get(ns)?.meaning ?? `${ns}.<field>`}
              className="rounded border border-line bg-surface px-1.5 py-0.5 text-[11px] text-ink"
            >
              {nsText.get(ns)?.title ?? ns}
            </span>
            </Learnable>
          ))}
        </div>
        {meta.namespaces.includes("row") ? (
          <p className="text-[11px] text-ink-muted" data-testid="universe-fields-hint">
            {nsText.get("row")?.title ?? "row"} fields are the fields the Universe query returns
            {shown.length ? (
              <>
                : <span className="font-mono [overflow-wrap:anywhere]">{shown.join(", ")}</span>
                {more > 0 ? ` and ${more} more` : ""}, plus <span className="font-mono">in_universe</span>
              </>
            ) : null}
            . To read another, add it under Returned fields
            {slot === "universe" ? " in the query above." : " on the Universe tab."}
          </p>
        ) : null}
      </section>

      <section aria-label="Its actions" className="space-y-1">
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-[11px] font-semibold text-ink-muted">Actions</span>
          {meta.actions.map((action) => (
            <Learnable key={action} topic={`action:${action}`}>
            <code
              title={actionDocs.get(action)}
              className="rounded bg-surface-sunk px-1.5 py-0.5 text-[11px] text-ink"
            >
              {action}
            </code>
            </Learnable>
          ))}
        </div>
        <Learnable topic="glossary:no_match" value={meta.no_match}>
        <p
          data-testid="no-match"
          data-stops-run={stops ? "true" : undefined}
          className={cn("text-[11px]", stops ? "font-semibold text-danger" : "text-ink-muted")}
        >
          When no rule matches: <strong>{meta.no_match}</strong>
          {stops ? ". The run stops." : "."}
        </p>
        </Learnable>
      </section>

      {fixed.length ? <FixedLine slot={slot} fixed={fixed} /> : null}
    </header>
  );
}

/**
 * What SigmaRail does on its own, as one line that opens the slot's Learn topic, which lists each
 * behaviour with its records (#715 C7): the rules come first on the page. Without Learn, or
 * with no served topic for the slot, the line opens the list in place.
 */
function FixedLine({ slot, fixed }: { slot: V3SlotKey; fixed: { id: string; text: string }[] }) {
  const learn = useLearn();
  const [open, setOpen] = useState(false);
  const inLearn = Boolean(learn?.topic(`slot:${slot}`)?.fixed?.length);
  return (
    <Learnable topic={`slot:${slot}`} id={`fixed:${slot}`}>
    <aside aria-label="What SigmaRail does on its own" className="text-[11px] text-ink-muted">
      <button
        type="button"
        data-testid="fixed-line"
        aria-expanded={inLearn ? undefined : open}
        className="rounded font-semibold text-ink-muted hover:text-ink focus:outline-none focus:ring-1 focus:ring-accent"
        onClick={() => {
          if (inLearn && learn) {
            learn.setEnabled(true);
            learn.open(`slot:${slot}`);
          } else {
            setOpen((v) => !v);
          }
        }}
      >
        What SigmaRail does on its own ({fixed.length}) {inLearn ? "›" : open ? "▾" : "▸"}
      </button>
      {!inLearn && open ? (
        <ul className="mt-1 list-disc space-y-1 rounded-md bg-surface-sunk p-2.5 pl-6">
          {fixed.map((item) => (
            <li key={item.id} data-fixed={item.id}>
              {item.text}
            </li>
          ))}
        </ul>
      ) : null}
    </aside>
    </Learnable>
  );
}
