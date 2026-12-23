import { useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";

export function CopyIdBadge({
  id,
  label,
  truncate = true,
  head = 8,
  tail = 6,
  className = "",
}: {
  id: string;
  label?: string;
  truncate?: boolean;
  head?: number;
  tail?: number;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);

  if (!id) return null;

  const displayId =
    truncate && id.length > head + tail + 2
      ? `${id.slice(0, head)}…${id.slice(-tail)}`
      : id;

  const handleCopyId = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(id);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback if clipboard API is restricted
      const textarea = document.createElement("textarea");
      textarea.value = id;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };


  return (
    <span
      className={`inline-flex min-w-0 max-w-full items-center gap-1.5 rounded border border-line bg-surface-sunk/80 px-2 py-0.5 font-mono text-[10.5px] text-ink transition-colors hover:border-accent/40 ${className}`}
      title={`Click to copy full ID: ${id}`}
    >
      {label ? (
        <span className="shrink-0 text-[9px] uppercase font-bold text-ink-faint tracking-wider">
          {label}:
        </span>
      ) : null}
      <span className="min-w-0 truncate font-semibold select-all">{displayId}</span>

      <Button
        type="button"
        onClick={handleCopyId}
        variant="ghost"
        size="sm"
        className="h-auto min-h-6 shrink-0 rounded px-1 py-0.5 text-[10px] text-ink-muted hover:bg-surface hover:text-accent"
        aria-label={copied ? "ID copied" : "Copy ID to clipboard"}
        title="Copy ID to clipboard"
      >
        {copied ? "✓ Copied" : "📋"}
      </Button>
    </span>
  );
}
