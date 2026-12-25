/** Every sentence of the panel test (ADR 0144 rule 7). It runs on the person's own SigmaRail connection. */

/** The ID the save button names. No strategy should have it, so SigmaRail should refuse the save. */
export const THROWAWAY_STRATEGY = "panel-test-no-such-strategy";
export const THROWAWAY_NAME = "Panel test";

export const WORDS = {
  title: "SigmaRail panel test",
  intro:
    "This panel checks that SigmaRail can draw in this chat and that its buttons reach SigmaRail. It uses your own SigmaRail connection. Opening it asked SigmaRail for nothing.",
  connecting: "Connecting to the chat app.",
  /** `buttons`: `mayCall` below. A display or platform the chat app did not give reads `notSaid`. */
  connected: (buttons: string, display: string, platform: string) =>
    `Connected to the chat app. Buttons may call SigmaRail: ${buttons}. Display: ${display}. Platform: ${platform}.`,
  mayCall: { yes: "yes", notSaid: "the chat app did not say" },
  notSaid: "not said",
  notConnected: (reason: string) => `This panel could not connect to the chat app, so its buttons can do nothing: ${reason}`,
  read: "Read data readiness",
  readHint: "Asks SigmaRail which data is ready. It changes nothing.",
  write: "Try a save",
  writeHint: `Asks SigmaRail to rename the strategy with the ID “${THROWAWAY_STRATEGY}” to “${THROWAWAY_NAME}”. No strategy should have that ID, so SigmaRail should refuse and save nothing. That refusal is the result that shows the button works. The request names no other strategy.`,
  waiting: "Waiting for SigmaRail.",
  /** The read button, above a readiness answer. */
  answered: "SigmaRail answered:",
  /** The read button, above anything else that came back, such as a server's error page. */
  readUnreadable: "What came back is not a readiness answer this panel can read, so it is not known whether this button reached SigmaRail:",
  readEmpty: "The reply was empty, so it is not known whether this button reached SigmaRail.",
  /** The read button, above an error that came back: it may be the chat app's, not SigmaRail's. */
  readError: "The request came back as an error:",
  /** The call failed, which can happen after the request was sent. */
  noAnswer: (reason: string) => `No answer came back, so it is not known whether this button reached SigmaRail: ${reason}`,
  /** The save button's result, chosen by the shape of the answer and shown above the whole of it. */
  save: {
    expected: "The expected result: SigmaRail refused, because no strategy has this ID. Nothing was saved. This button reaches SigmaRail.",
    refusedOtherwise:
      "SigmaRail refused, but not for the expected reason. Nothing was saved. This button reaches SigmaRail. What SigmaRail said:",
    saved: `Not the expected result: SigmaRail saved the change. A strategy has the ID “${THROWAWAY_STRATEGY}” and is now named “${THROWAWAY_NAME}”.`,
    error: `Not the expected result: the request came back as an error, not as SigmaRail's refusal. It can save nothing unless a strategy has the ID “${THROWAWAY_STRATEGY}”. What came back:`,
    unreadable: "What came back is not a save answer this panel can read, so it is not known whether anything was saved:",
    empty: "The reply was empty, so it is not known whether anything was saved.",
  },
};
