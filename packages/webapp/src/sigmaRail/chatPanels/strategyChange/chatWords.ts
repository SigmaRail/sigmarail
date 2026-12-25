/**
 * The words the strategy change panel needs only inside a chat app: what it shows before a proposal
 * arrives, and what it tells the assistant. The panel's own words are in `words.ts`.
 */
import type { PanelReport } from "./panelHost";

export const CHAT_WORDS = {
  connecting: "Connecting to the chat app.",
  waiting: "Waiting for the assistant's proposed changes.",
  notConnected: (reason: string) =>
    `This panel could not connect to the chat app, so it can't show or save any changes: ${reason}`,
  noProposal:
    "The assistant opened this panel without a proposal it can show. Nothing was tried or saved. Ask the assistant to propose the changes again.",
};

/** What the assistant is told after each change of the panel, complete as text (ADR 0144 rules 5 and 7). */
export function reportText(report: PanelReport): string {
  const ticked = report.tickedOperations.length;
  const said: Record<PanelReport["status"], string> = {
    not_saved: "Nothing has been saved.",
    saved: `The person saved the ticked operations from the panel.${
      report.savedHash ? ` The strategy's hash is now ${report.savedHash}.` : ""
    }`,
    discarded: "The person discarded the proposal in the panel. Nothing was saved.",
    holds_changes: `The strategy already holds these changes.${
      report.savedHash ? ` Its hash is ${report.savedHash}.` : " No save from this panel was seen to store them, so don't say who saved them."
    }`,
    save_not_confirmed:
      "A save was sent from the panel and no answer came back, so the strategy may or may not hold these changes. Read the strategy before you say what was saved, and before you send any edit.",
  };
  return [
    `Strategy change panel: ${ticked} of ${report.proposedOperations} proposed operations ${ticked === 1 ? "is" : "are"} ticked.`,
    said[report.status],
    `Ticked operations, as they would be sent: ${JSON.stringify(report.tickedOperations)}`,
  ].join(" ");
}
