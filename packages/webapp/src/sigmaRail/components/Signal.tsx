import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, HelpCircle, XCircle, type LucideIcon } from "lucide-react";

export type SignalTone = "positive" | "caution" | "negative" | "unknown";

/** What a signal says when the caller gives no words of its own. */
export const SIGNAL_WORD: Record<SignalTone, string> = {
  positive: "Positive",
  caution: "Caution",
  negative: "Negative",
  unknown: "Unknown",
};

const LOOK: Record<SignalTone, { icon: LucideIcon; color: string }> = {
  positive: { icon: CheckCircle2, color: "text-positive" },
  caution: { icon: AlertTriangle, color: "text-caution" },
  negative: { icon: XCircle, color: "text-negative" },
  unknown: { icon: HelpCircle, color: "text-ink-muted" },
};

const SIZE = {
  sm: { text: "gap-1 text-[12px]", icon: "h-3.5 w-3.5" },
  md: { text: "gap-1.5 text-sm", icon: "h-4 w-4" },
};

/** Good, take care, bad or unknown: always an icon and words with the colour, never the colour alone (#1691). */
export function Signal({ tone, children, size = "sm" }: { tone: SignalTone; children?: ReactNode; size?: "sm" | "md" }) {
  const { icon: Icon, color } = LOOK[tone];
  const noWords = children == null || children === "" || typeof children === "boolean";
  return (
    <span data-tone={tone} className={`inline-flex items-center font-medium ${SIZE[size].text} ${color}`}>
      <Icon className={`shrink-0 ${SIZE[size].icon}`} aria-hidden="true" />
      <span>{noWords ? SIGNAL_WORD[tone] : children}</span>
    </span>
  );
}
