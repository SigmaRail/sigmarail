import { Tooltip, TooltipContent, TooltipTrigger } from "@sb/webapp-core/components/ui/tooltip";
import { cn } from "@sb/webapp-core/lib/utils";
import { useRef, useState, type ReactNode } from "react";

import { MISSING } from "../../lib/format";

import type { Figure } from "./types";
import { EXPLAIN, LOSS, NOT_YET_AVAILABLE } from "./words";

/** What the page shows for a figure: its value, or which of the empty cases it is. */
export type Shown =
  | { kind: "value"; value: number }
  | { kind: "not_available" }
  | { kind: "dash"; why: "unknown" | "restated_only" | "negative_ev" }
  | { kind: "loss"; why: "loss" | "ebit_loss" | "ebitda_loss" };

export function show(figure: Figure): Shown {
  if (figure.state === "known") return { kind: "value", value: figure.value };
  return figure.state === "not_available" ? { kind: "not_available" } : { kind: "dash", why: "unknown" };
}

/** A restated figure may not have been known on an earlier date, so there it isn't shown, and the server sends none. */
export function showFiled(figure: Figure, { restated, earlierDate }: { restated: boolean; earlierDate: boolean }): Shown {
  if (restated && earlierDate && figure.state !== "not_available") return { kind: "dash", why: "restated_only" };
  return show(figure);
}

/** A price to earnings ratio below zero is a loss: the price is never negative. */
export function showPe(pe: Figure): Shown {
  return pe.state === "known" && pe.value < 0 ? { kind: "loss", why: "loss" } : show(pe);
}

/**
 * EV/EBIT and EV/EBITDA need the enterprise value itself: with cash above market value and debt
 * the ratio's sign flips, so neither sign can be read. When it isn't known, neither is the ratio.
 */
export function showEvRatio(ratio: Figure, ev: Figure, loss: "ebit_loss" | "ebitda_loss"): Shown {
  if (ratio.state === "not_available") return { kind: "not_available" };
  if (ev.state === "known" && ev.value < 0) return { kind: "dash", why: "negative_ev" };
  if (ratio.state !== "known" || ev.state !== "known") return { kind: "dash", why: "unknown" };
  return ratio.value < 0 ? { kind: "loss", why: loss } : show(ratio);
}

/** What shows that a word has an explanation. */
export const CUE = "underline decoration-dotted underline-offset-2";

/** Whether an explanation is open, when a table row opens it too. */
export type Opened = { open: boolean; onOpenChange: (open: boolean) => void };

/** The bubble's distance from the window's edges. */
const EDGE = 8;
/** Room for a bar's detail at its longest, three lines. */
const DETAIL_HEIGHT = 72;

/**
 * Text or a mark that explains itself on hover, focus or tap. A tap on the bubble or outside it
 * closes it. `below` keeps the bubble off whatever is above: with no room under the mark, the
 * bubble moves up over the mark itself.
 */
export function Explain({
  text,
  children,
  className,
  label,
  below = false,
  opened,
}: {
  text: string;
  children: ReactNode;
  className?: string;
  label?: string;
  below?: boolean;
  opened?: Opened;
}) {
  const [own, setOwn] = useState(false);
  const { open, onOpenChange } = opened ?? { open: own, onOpenChange: setOwn };
  const trigger = useRef<HTMLButtonElement>(null);
  const [offset, setOffset] = useState(4);
  const change = (next: boolean) => {
    if (next && below && trigger.current) {
      const room = window.innerHeight - trigger.current.getBoundingClientRect().bottom;
      setOffset(Math.min(4, room - EDGE - DETAIL_HEIGHT));
    }
    onOpenChange(next);
  };
  return (
    <Tooltip open={open} onOpenChange={change} delayDuration={150}>
      <TooltipTrigger
        ref={trigger}
        type="button"
        aria-label={label}
        // Radix closes on press, which would hide the text from a tap.
        onPointerDown={(event) => event.preventDefault()}
        onClick={(event) => {
          event.preventDefault();
          change(true);
        }}
        className={cn("rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent", className)}
      >
        {children}
      </TooltipTrigger>
      <TooltipContent
        side={below ? "bottom" : "top"}
        sideOffset={offset}
        // A top edge that never fits keeps Radix from turning the bubble upwards.
        collisionPadding={below ? { top: 10_000, right: EDGE, bottom: EDGE, left: EDGE } : EDGE}
        onClick={(event) => {
          // React passes a click in the bubble on to the row it belongs to, which would open it again.
          event.stopPropagation();
          change(false);
        }}
        className="max-w-[17rem] whitespace-normal text-left text-xs font-normal leading-snug"
      >
        {text}
      </TooltipContent>
    </Tooltip>
  );
}

const HATCH =
  "bg-[repeating-linear-gradient(135deg,transparent_0_5px,hsl(var(--foreground)/0.07)_5px_6px)]";

/** The words on a hatched ground. `fill` covers a whole missing column or chart. */
export function NotYetAvailable({ fill = false, opened }: { fill?: boolean; opened?: Opened }) {
  return (
    <Explain
      text={EXPLAIN.not_available}
      opened={opened}
      className={cn(
        HATCH,
        "text-[11px] leading-[17px] text-ink-muted",
        fill ? "flex h-full w-full items-center justify-center px-2 text-center" : "whitespace-nowrap px-1.5 text-right",
      )}
    >
      {NOT_YET_AVAILABLE}
    </Explain>
  );
}

/** A figure as text only, for a place whose tap does something else. */
export function PlainFigure({ shown, format }: { shown: Shown; format: (value: number) => string }) {
  switch (shown.kind) {
    case "value":
      return format(shown.value);
    case "not_available":
      return <span className={cn(HATCH, "whitespace-nowrap px-1.5 text-[11px] leading-[17px] text-ink-muted")}>{NOT_YET_AVAILABLE}</span>;
    case "dash":
      return MISSING;
    case "loss":
      return LOSS;
  }
}

export function ShownFigure({
  shown,
  format,
  tone = false,
  opened,
}: {
  shown: Shown;
  format: (value: number) => string;
  tone?: boolean;
  opened?: Opened;
}) {
  switch (shown.kind) {
    case "value":
      return (
        <span
          className={cn(
            "whitespace-nowrap",
            tone && shown.value > 0 && "text-emerald-700 dark:text-emerald-400",
            tone && shown.value < 0 && "text-rose-700 dark:text-rose-400",
          )}
        >
          {format(shown.value)}
        </span>
      );
    case "not_available":
      return <NotYetAvailable opened={opened} />;
    case "dash":
      return (
        <Explain text={EXPLAIN[shown.why]} opened={opened} className={cn("min-w-6 text-right", shown.why === "negative_ev" && CUE)}>
          {MISSING}
        </Explain>
      );
    case "loss":
      return <Explain text={EXPLAIN[shown.why]} opened={opened} className={CUE}>{LOSS}</Explain>;
  }
}
