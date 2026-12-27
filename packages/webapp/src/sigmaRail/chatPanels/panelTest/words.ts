/** Every sentence of the panel test (ADR 0144 rule 7). It runs on the person's own SigmaRail connection. */

/** The ID the save button names. No strategy should have it, so SigmaRail should refuse the save. */
export const THROWAWAY_STRATEGY = "panel-test-no-such-strategy";
export const THROWAWAY_NAME = "Panel test";

/** What the third button posts into the chat as the person's message. */
export const POSTED_MESSAGE = "The panel test posted this message. Please reply with the word received.";

export const WORDS = {
  title: "SigmaRail panel test",
  intro:
    "This panel checks that SigmaRail can draw in this chat and that its buttons reach SigmaRail. It also tests whether a panel can post a message into the chat. It uses your own SigmaRail connection. Opening it asked SigmaRail for nothing.",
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
  /** The third button. It asks the chat app, not SigmaRail. */
  post: {
    title: "Post a message",
    button: "Post it",
    hint: `Asks the app to post this message into the chat as yours: “${POSTED_MESSAGE}” The expected result is that the message appears in the chat and Claude replies to it.`,
    /** Shown before the click, once the chat app has connected. */
    supported: "The app says panels can post messages.",
    supportNotSaid: "The app does not say that panels can post messages. You can still try.",
    supportUnknown: "It is not known whether the app lets panels post messages.",
    waiting: "Waiting for the app.",
    /** Accepting the request does not show that the message reached the chat. */
    accepted: "The app accepted the message. Look for it in the chat.",
    refused: "The app refused the message. What the app answered:",
    failed: (reason: string) => `The request ended in an error, so it is not known whether the message was posted: ${reason}`,
  },
  /** The charts, drawn from lines the panel makes up itself. */
  charts: {
    title: "Two charts",
    madeUp: "These lines are made up. They are not a backtest, and SigmaRail was not asked for them.",
    hint: "Touch or point at a chart to see one session's date and values.",
    sessions: (count: number) => `${count.toLocaleString("en-US")} sessions`,
    strategy: "Made-up strategy",
    benchmark: "Made-up benchmark",
  },
  /** Whether the app hands a panel data that it keeps out of the conversation. */
  panelOnly: {
    title: "Data for the panel only",
    hint: "The answer that opened this panel has one part marked for the panel and not for the conversation. It holds no market or strategy data.",
    waiting: "Waiting for the app to give this panel the answer that opened it.",
    received: "This panel received the marked part, and it was not in the rest of the answer.",
    notReceived: "This panel did not receive the marked part. A panel in this app has to ask SigmaRail for its data itself.",
    alsoOpen: "The marked part was also in the rest of the answer, which the conversation can hold.",
  },
};
