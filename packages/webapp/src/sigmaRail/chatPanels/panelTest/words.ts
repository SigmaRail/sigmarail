/** Every sentence of the panel test (ADR 0144 rule 7). It is a throwaway for the test account. */

/** The strategy the save button names. No strategy has this name, so the save is refused. */
export const THROWAWAY_STRATEGY = "panel-test-no-such-strategy";

export const WORDS = {
  title: "SigmaRail panel test",
  intro: "This panel checks that SigmaRail can draw in this chat and that its buttons reach SigmaRail. Opening it asked SigmaRail for nothing.",
  connecting: "Connecting to the chat app.",
  connected: (buttons: string, shownAs: string) =>
    `Connected to the chat app. It says buttons may call tools: ${buttons}. Shown as: ${shownAs}.`,
  notConnected: (reason: string) => `This panel could not connect to the chat app, so its buttons can do nothing: ${reason}`,
  read: "Read data readiness",
  readHint: "Asks SigmaRail which data is ready. It changes nothing.",
  write: "Try a save",
  writeHint: `Asks SigmaRail to rename a strategy called “${THROWAWAY_STRATEGY}”. No strategy should have that name, so SigmaRail should refuse and save nothing. No other strategy is named.`,
  waiting: "Waiting for SigmaRail.",
  answered: "SigmaRail answered:",
  refused: "SigmaRail refused the request:",
  noAnswer: (reason: string) => `No answer came back, so this button did not reach SigmaRail: ${reason}`,
};
