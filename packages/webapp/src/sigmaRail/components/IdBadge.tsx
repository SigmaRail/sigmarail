import { useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";

/**
 * The one id control (#1004): a fixed label per kind, the same length everywhere (the first 8
 * characters), the full id in the hover and on copy. Ids stay out of running text; a page puts
 * this badge at a row's end or in its Details. The labels are the page's own words for each thing
 * (#1005): a run is a "Backtest", and a content hash is always a "Version".
 */
export type IdKind = "backtest" | "strategy" | "version" | "deployment" | "trade";

export const ID_LABEL: Record<IdKind, string> = {
  backtest: "Backtest",
  strategy: "Strategy",
  version: "Version",
  deployment: "Deployment",
  trade: "Trade",
};

/** How many characters of an id the badge shows. */
export const ID_SHOWN = 8;

/** A strategy id is a readable slug, shown whole up to this length; past it, cut with "…". */
export const SLUG_SHOWN = 24;

export function shortId(id: string, kind?: IdKind): string {
  if (kind === "strategy") return id.length > SLUG_SHOWN ? `${id.slice(0, SLUG_SHOWN - 1)}…` : id;
  return id.length > ID_SHOWN ? id.slice(0, ID_SHOWN) : id;
}

async function copy(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Where the clipboard API is refused, copy through a hidden text box.
    const box = document.createElement("textarea");
    box.value = text;
    document.body.appendChild(box);
    box.select();
    document.execCommand("copy");
    document.body.removeChild(box);
  }
}

export function IdBadge({ kind, id, className = "" }: { kind: IdKind; id: string | null | undefined; className?: string }) {
  const [copied, setCopied] = useState(false);
  if (!id) return null;
  const label = ID_LABEL[kind];
  return (
    <span
      data-testid={`id-badge-${kind}`}
      className={`inline-flex items-center gap-1 rounded border border-line bg-surface-sunk/80 px-1.5 py-0.5 text-[10.5px] text-ink ${className}`}
      title={`${label} id: ${id}`}
    >
      <span className="text-ink-faint">{label}</span>
      <span className="font-mono font-semibold">{shortId(id, kind)}</span>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-auto min-h-6 rounded px-1 py-0.5 text-[10px] text-ink-muted hover:bg-surface hover:text-accent"
        aria-label={copied ? `${label} id copied` : `Copy ${label.toLowerCase()} id`}
        onClick={async (event) => {
          event.stopPropagation();
          await copy(id);
          setCopied(true);
          setTimeout(() => setCopied(false), 2000);
        }}
      >
        {copied ? "Copied" : "Copy"}
      </Button>
    </span>
  );
}
