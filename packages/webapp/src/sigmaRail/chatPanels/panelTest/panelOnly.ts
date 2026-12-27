/**
 * Whether a panel can be given data that the conversation is not (ADR 0147 rule 5). The opening
 * query marks one field `@private`; the MCP server then leaves it out of the open answer and sends
 * the whole answer in the metadata, which a chat app may or may not hand to the panel.
 */
import { WORDS } from "./words";

export type OpeningResult = {
  content?: unknown;
  structuredContent?: unknown;
  _meta?: { structuredContent?: unknown; [key: string]: unknown } | undefined;
};

/** The marked field's name in the opening query. */
const FIELD = "panelOnly";

/** The field's name appears nowhere else in an answer, so finding the name finds the field. */
const holdsField = (part: unknown) => (JSON.stringify(part) ?? "").includes(FIELD);

function received(result: OpeningResult): string {
  if (holdsField(result.content) || holdsField(result.structuredContent)) return WORDS.panelOnly.alsoOpen;
  return holdsField(result._meta?.structuredContent) ? WORDS.panelOnly.received : WORDS.panelOnly.notReceived;
}

export function drawPanelOnly(root: HTMLElement, onOpeningResult: (listener: (result: OpeningResult) => void) => void): void {
  const [title, hint, status] = (["h2", "p", "p"] as const).map((tag) => root.appendChild(document.createElement(tag)));
  title.textContent = WORDS.panelOnly.title;
  hint.textContent = WORDS.panelOnly.hint;
  status.setAttribute("role", "status");
  status.textContent = WORDS.panelOnly.waiting;
  onOpeningResult((result) => (status.textContent = received(result)));
}
