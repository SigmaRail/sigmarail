import { Tooltip, TooltipContent, TooltipTrigger } from "@sb/webapp-core/components/ui/tooltip";
import { cn } from "@sb/webapp-core/lib/utils";
import { useState, type ReactNode } from "react";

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

/** A restated figure may not have been known on an earlier date, so there it isn't shown. */
export function showFiled(figure: Figure, { restated, earlierDate }: { restated: boolean; earlierDate: boolean }): Shown {
  if (restated && earlierDate && figure.state === "known") return { kind: "dash", why: "restated_only" };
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

/** Text or a mark that explains itself on hover, focus or tap. */
export function Explain({
  text,
  children,
  className,
  label,
  side,
}: {
  text: string;
  children: ReactNode;
  className?: string;
  label?: string;
  side?: "top" | "bottom";
}) {
  const [open, setOpen] = useState(false);
  return (
    <Tooltip open={open} onOpenChange={setOpen} delayDuration={150}>
      <TooltipTrigger
        type="button"
        aria-label={label}
        // Radix closes on press, which would hide the text from a tap.
        onPointerDown={(event) => event.preventDefault()}
        onClick={(event) => {
          event.preventDefault();
          setOpen(true);
        }}
        className={cn("rounded-sm focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent", className)}
      >
        {children}
      </TooltipTrigger>
      <TooltipContent side={side} className="max-w-[17rem] whitespace-normal text-left text-xs font-normal leading-snug">
        {text}
      </TooltipContent>
    </Tooltip>
  );
}

const HATCH =
  "bg-[repeating-linear-gradient(135deg,transparent_0_5px,hsl(var(--foreground)/0.07)_5px_6px)]";

/** The words on a hatched ground. `fill` covers a whole missing column or chart. */
export function NotYetAvailable({ fill = false }: { fill?: boolean }) {
  return (
    <Explain
      text={EXPLAIN.not_available}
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

export function ShownFigure({ shown, format, tone = false }: { shown: Shown; format: (value: number) => string; tone?: boolean }) {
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
      return <NotYetAvailable />;
    case "dash":
      return <Explain text={EXPLAIN[shown.why]} className="min-w-6 text-right">{MISSING}</Explain>;
    case "loss":
      return <Explain text={EXPLAIN[shown.why]}>{LOSS}</Explain>;
  }
}
