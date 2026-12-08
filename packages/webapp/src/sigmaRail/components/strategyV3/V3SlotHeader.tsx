import { cn } from "../../lib/utils";
import { Learnable } from "../../learn/Learnable";
import type { V3Authoring, V3Document, V3SlotKey } from "./v3Document";
import { FIXED_BEHAVIOUR, SLOT_QUESTIONS, namespaceName } from "./v3SlotFacts";

/** Returned field names shown before "and N more". */
const FIELDS_SHOWN = 8;

export type V3SlotHeaderProps = {
  slot: V3SlotKey;
  authoring: V3Authoring;
  doc: V3Document;
};

/**
 * What a slot decides, what its rules read, its actions and what no match means, then what
 * SigmaRail does on its own (ADR 0054 rule 1, issue #625). Namespaces, actions, the decision
 * unit and the no-match text come from the Spec's served slot table.
 */
export function V3SlotHeader({ slot, authoring, doc }: V3SlotHeaderProps) {
  const meta = authoring.slots.find((s) => s.slot === slot);
  if (!meta) return null;
  const actionDocs = new Map(authoring.actions.map((a) => [a.type, a.doc ?? undefined]));
  const stops = slot === "execution";
  const fields = Object.keys(doc.universe.query?.fields ?? {});
  const shown = fields.slice(0, FIELDS_SHOWN);
  const more = fields.length - shown.length;

  return (
    <header aria-label={`${slot} slot`} className="space-y-2 border-b border-line pb-3" data-testid="slot-header">
      <section aria-label="What this slot decides">
        <p className="text-[13px] font-semibold text-ink">{SLOT_QUESTIONS[slot]}</p>
        <p className="text-[11px] text-ink-muted">Rules run for {meta.decision_unit}.</p>
      </section>

      <section aria-label="What its rules can read" className="space-y-1">
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-[11px] font-semibold text-ink-muted">Rules can read</span>
          {meta.namespaces.map((ns) => (
            <Learnable key={ns} topic={`namespace:${ns}`}>
            <span
              data-ns={ns}
              title={`${ns}.<field>`}
              className="rounded border border-line bg-surface px-1.5 py-0.5 text-[11px] text-ink"
            >
              {namespaceName(ns)}
            </span>
            </Learnable>
          ))}
        </div>
        {meta.namespaces.includes("row") ? (
          <p className="text-[11px] text-ink-muted" data-testid="universe-fields-hint">
            Universe fields are the fields the Universe query returns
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

      <Learnable topic={`slot:${slot}`} id={`fixed:${slot}`}>
      <aside
        aria-label="What SigmaRail does on its own"
        className="space-y-1 rounded-md bg-surface-sunk p-2.5 text-[11px] text-ink-muted"
      >
        <h4 className="font-semibold text-ink">What SigmaRail does on its own</h4>
        <ul className="list-disc space-y-1 pl-4">
          {FIXED_BEHAVIOUR[slot].map((item) => (
            <li key={item.text}>
              {item.text}{" "}
              {item.record ? (
                <a
                  href={item.record.href}
                  target="_blank"
                  rel="noreferrer"
                  className="whitespace-nowrap text-accent hover:underline"
                >
                  ({item.record.label})
                </a>
              ) : (
                <span className="whitespace-nowrap italic">(no record yet)</span>
              )}
              {item.change ? (
                <>
                  {" "}
                  <a href={item.change.href} target="_blank" rel="noreferrer" className="text-accent hover:underline">
                    {item.change.text}
                  </a>
                </>
              ) : null}
            </li>
          ))}
        </ul>
      </aside>
      </Learnable>
    </header>
  );
}
