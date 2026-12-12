import { NO_PLAIN_NAME, type ServedName } from "../lib/servedTitle";

/**
 * A served name on the page (#1004): its title, with the exact name in the hover for someone who
 * needs it for the SigmaRail MCP. A name with no plain name yet shows the exact name in code style
 * with a small mark, so the gap is visible and two such names still read apart.
 */
export function ServedNameText({ name, className = "" }: { name: ServedName; className?: string }) {
  if (name.source === "none") {
    return (
      <span className={className} title={`Exact name: ${name.exact}. It has ${NO_PLAIN_NAME}.`} data-exact-name={name.exact}>
        <code className="font-mono">{name.exact}</code>{" "}
        <span className="text-[0.85em] text-ink-faint">({NO_PLAIN_NAME})</span>
      </span>
    );
  }
  return (
    <span className={className} title={`Exact name: ${name.exact}`} data-exact-name={name.exact}>
      {name.text}
    </span>
  );
}
