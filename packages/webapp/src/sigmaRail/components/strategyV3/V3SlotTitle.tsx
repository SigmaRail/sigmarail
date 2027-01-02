import { useLearn } from "../../learn/LearnProvider";
import { Learnable } from "../../learn/Learnable";
import type { V3Authoring, V3SlotKey } from "./v3Document";

/** Studio's own names for the five slots, for any surface that has no served slot title. */
export const SLOT_NAMES: Record<V3SlotKey, string> = {
  universe: "Universe",
  alpha: "Alpha",
  portfolio: "Portfolio",
  risk: "Risk",
  execution: "Execution",
};

export type V3SlotTitleProps = {
  slot: V3SlotKey;
  authoring: V3Authoring;
};

/**
 * A slot page's one title row (#810, #750 re-spec): the slot's name, then a Learn "?" button.
 * Both open the slot's first topic in the Learn sidecar, where the teaching now lives; nothing
 * else sits above the slot's content. The name is the tour's `slot:<slot>` anchor.
 */
export function V3SlotTitle({ slot, authoring }: V3SlotTitleProps) {
  const learn = useLearn();
  const meta = authoring.slots.find((s) => s.slot === slot) as { title?: string | null } | undefined;
  const name = meta?.title || SLOT_NAMES[slot];
  const topic = `slot:${slot}`;
  // Below 900px this opens the help modal and leaves Learn mode as it was (#849 item 7).
  const openTopic = (event?: { currentTarget: EventTarget }) => {
    learn?.explain(topic, undefined, event?.currentTarget instanceof HTMLElement ? event.currentTarget : null);
  };

  return (
    <div className="flex items-center gap-1.5" data-testid="slot-title">
      <h2 className="text-[15px] leading-tight font-semibold text-heading">
        {learn ? (
          <Learnable topic={topic} id={topic}>
            <button
              type="button"
              className="rounded hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
              title={`What ${name} does`}
              onClick={openTopic}
            >
              {name}
            </button>
          </Learnable>
        ) : (
          name
        )}
      </h2>
      {learn ? (
        <button
          type="button"
          data-learn-pass=""
          aria-label={`Learn: what ${name} does`}
          title={`What ${name} does`}
          onClick={openTopic}
          className="inline-flex h-5 w-5 items-center justify-center rounded-full border border-line text-[11px] font-semibold text-ink-muted hover:bg-surface-sunk hover:text-ink focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          ?
        </button>
      ) : null}
    </div>
  );
}
