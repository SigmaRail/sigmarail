/**
 * The words the strategy change panel needs only inside a chat app: what it shows before a proposal
 * arrives, and what it tells the assistant. The panel's own words are in `words.ts`.
 */
import type { PanelReport } from "./panelHost";

export const CHAT_WORDS = {
  connecting: "Connecting to the chat app.",
  waiting: "Waiting for the assistant's proposed changes.",
  /** Shown only in place of "connecting": no tool is called before the connection. */
  notConnected: (reason: string) =>
    `This panel could not connect to the chat app, so it can't show or save any changes: ${reason} Nothing was tried or saved from this panel.`,
  /** Shown only where no proposal was shown: a page keeps the first proposal it shows. */
  noProposal:
    "The assistant opened this panel without a proposal it can show. Nothing was tried or saved from this panel. Ask the assistant to propose the changes again.",
};

const LATER_PROPOSAL =
  "This panel still shows the proposal it was opened with. A later proposal sent to it was not shown, so the person has not seen it. Don't describe it as shown. If sending it again does not open a new panel, describe those changes in the chat.";
const THEIR_VALUE =
  "Where the person changed a value in the panel and the panel tried it, the list has their value, not the one you proposed.";
const STILL_TYPING = "Where they are still typing, or typed a value the panel can't send, the list does not have what they typed.";

/**
 * What the assistant is told after each change of the panel, complete as text (ADR 0144 rules 5
 * and 7). `laterProposal`: a proposal was sent to this page after the one it shows.
 */
export function reportText(report: PanelReport, laterProposal = false): string {
  const ticked = report.tickedOperations.length;
  const hash = report.strategyHash;
  const list = JSON.stringify(report.tickedOperations);
  const asSent = `Ticked operations, as they would be sent: ${list}`;
  // Per status: what is known of a save, then the list, which for a save that was sent is what was sent.
  const said: Record<PanelReport["status"], (string | null)[]> = {
    not_saved: [
      `${THEIR_VALUE} ${STILL_TYPING}`,
      "Nothing has been saved from this panel.",
      ticked ? asSent : "No operation is ticked.",
    ],
    saved: [
      THEIR_VALUE,
      `The person saved these operations from the panel.${hash ? ` The strategy's hash is now ${hash}; use it for any later edit.` : ""}`,
      `The operations saved: ${list}`,
    ],
    discarded: [null, "The person discarded the proposal in the panel. Nothing was saved from this panel.", null],
    holds_changes: [
      THEIR_VALUE,
      hash
        ? `The strategy holds exactly these changes. Its hash is ${hash}; use it for any later edit. A save was sent from this panel, but no answer said it stored them, so don't say who saved them.`
        : "The strategy holds exactly these changes. No save from this panel was seen to store them, so don't say who saved them.",
      `The operations tried: ${list}`,
    ],
    save_not_confirmed: [
      `${THEIR_VALUE} ${STILL_TYPING}`,
      "A save was sent from the panel and no answer said whether it was stored, so the strategy may or may not hold these changes. Read the strategy before you say what was saved, and before you send any edit.",
      ticked ? asSent : "No operation is ticked now. That does not show that nothing was saved.",
    ],
  };
  const [values, save, operations] = said[report.status];
  return [
    `Strategy change panel: ${ticked} of ${report.proposedOperations} proposed operations ${ticked === 1 ? "is" : "are"} ticked.`,
    laterProposal ? LATER_PROPOSAL : null,
    values,
    save,
    operations,
  ]
    .filter((sentence) => sentence !== null)
    .join(" ");
}
