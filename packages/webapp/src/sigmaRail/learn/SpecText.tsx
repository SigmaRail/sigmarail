import { Fragment, type ReactNode } from "react";

/**
 * Served teaching text as React nodes (#810). The Spec's slot profiles use a small subset of
 * Markdown: blank-line paragraphs, `- ` list lines, `**bold**`, `*italic*` and `` `code` ``.
 * Nothing else is read as markup, and no HTML is ever injected.
 */
export function SpecText({ text, className, testId }: { text: string; className?: string; testId?: string }) {
  const blocks = text.split(/\n{2,}/).map((b) => b.trim()).filter(Boolean);
  return (
    <div className={className ?? "space-y-1.5"} data-testid={testId}>
      {blocks.map((block, i) => {
        const lines = block.split("\n");
        const items = lines.filter((l) => l.startsWith("- "));
        const lead = lines.filter((l) => !l.startsWith("- "));
        if (!items.length) return <p key={i}>{inline(block.replace(/\n/g, " "))}</p>;
        return (
          <Fragment key={i}>
            {lead.length ? <p>{inline(lead.join(" "))}</p> : null}
            <ul className="list-disc space-y-1 pl-4">
              {items.map((item, j) => (
                <li key={j}>{inline(item.slice(2))}</li>
              ))}
            </ul>
          </Fragment>
        );
      })}
    </div>
  );
}

/** One line of served text with its inline marks (bold, italic, code), e.g. a topic's summary. */
export function SpecInline({ text }: { text: string }) {
  return <>{inline(text)}</>;
}

const TOKEN = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g;

function inline(text: string): ReactNode[] {
  return text.split(TOKEN).filter((part) => part !== "").map((part, i) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={i} className="rounded bg-surface-sunk px-1 font-mono text-[0.92em]">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return <strong key={i}>{inline(part.slice(2, -2))}</strong>;
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return <em key={i}>{inline(part.slice(1, -1))}</em>;
    return <Fragment key={i}>{part}</Fragment>;
  });
}
