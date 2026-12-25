/**
 * Every word the strategy change panel shows, as agreed on the panel's issue. A word changes there
 * first; none is written here that isn't agreed there.
 */

const changes = (n: number) => (n === 1 ? "1 change" : `${n} changes`);

/** Said once wherever an earlier save is not confirmed and no sentence on screen says so in its own words. */
const STILL_NOT_KNOWN = "It is still not known whether your earlier save went through.";

/** Above the list once the changes were tried on a newer version; said alone, or with what the list shows. */
const STRATEGY_CHANGED = "The strategy has changed since these changes were first shown.";
/** The label of the fold that holds a refusal's own message; a sentence names it. */
const WHAT_SIGMARAIL_SAID = "What SigmaRail said";

export const WORDS = {
  /** The title before any answer has given a name. */
  proposedChanges: "Proposed changes",
  /** The title when an answer came without a name. */
  nameUnknown: "Name unknown",
  /** Studio's own words for a strategy whose name is empty. */
  untitled: "Untitled strategy",
  status: { notSaved: "Not saved", saving: "Saving…", saved: "Saved", discarded: "Discarded", notConfirmed: "Save not confirmed" },
  region: (name: string | null, status: string | null) =>
    [name ? `Proposed changes to ${name}` : "Proposed changes", status].filter((part) => part).join(", "),
  ticked: (t: number, n: number) => `${t} of ${changes(n)} ticked`,
  /** Studio's name for the tab that holds the name, schedule, parameters and definitions. */
  settingsGroup: "Settings",

  added: "Added:",
  removed: "Removed:",
  changed: "Changed:",
  was: "Was:",
  now: "Now:",
  unknown: "unknown",
  noDescription: "No description is available for this change.",
  showValue: "Show value",
  /** Before a slot's rule order, on a rule the changes add: it names the rule, which the first row only describes. */
  ruleOrder: (title: string | null) => (title ? `“${title}” in the rule order:` : "Rule order:"),
  /** A line with neither a title nor a description: `Added: a part of Risk`. */
  partOf: (kind: string, group: string) => `${kind} a part of ${group}`,
  showAll: (n: number) => `Show all ${n} changes`,
  showFewer: "Show fewer changes",
  include: (group: string, line: string) => `Include: ${group}, ${line}`,
  includeSeveral: (n: number) => `Include these ${n} changes, which are made together`,
  fieldName: (title: string | null, unit: string | null) =>
    [title, "new value", unit].filter((part) => part).join(", "),
  percentOfEquity: (percent: number | string) => `${percent}% of equity`,
  percentUnit: "% of equity",
  percentUnitSpoken: "percent of equity",
  whatSigmaRailSaid: WHAT_SIGMARAIL_SAID,

  trying: "Trying the ticked changes…",
  loading: "Trying the changes…",
  altered: (proposed: string) => `You changed this. Proposed: ${proposed}.`,
  undo: "Undo",
  emptied: "Enter a value, or untick this change.",
  notANumber: "Enter a number, or untick this change.",
  askAssistant: "To change the proposal in words, ask the assistant.",
  help: "?",

  canRun: (before: string, after: string) => `Can run: ${before} before, ${after} after`,
  yes: "yes",
  no: "no",
  problems: (before: string, after: string) => `Problems: ${before} before, ${after} after`,
  more: "More",
  newProblem: "New",
  noLongerReported: "No longer reported:",
  requirementsNotMet: (before: string, after: string) => `Requirements not met: ${before} before, ${after} after`,
  requirementsNeverBlock: "A requirement that isn't met never blocks a save or a run.",
  requirementsNotChecked: "Requirements: not checked.",
  checksNotChecked: "Not checked, because a ticked change can't be made.",
  /** The refusal names no change. */
  checksListRefused: "Not checked, because SigmaRail refused the ticked changes.",
  checksNoneTicked: "Not checked, because no change is ticked.",
  cannotRunAfter:
    "With these changes the strategy can be saved, but a backtest of it is refused until its problems are fixed.",

  save: (t: number, name: string) => `Save ${changes(t)} to ${name ? `“${name}”` : "Untitled strategy"}`,
  /** The button when nothing is ticked: it is off, and says why above it. */
  saveNone: "Save",
  discard: "Discard",
  saved: (t: number, name: string) =>
    `${changes(t)} ${t === 1 ? "was" : "were"} saved to ${name ? `“${name}”` : "Untitled strategy"}.`,
  unsaved: (u: number) => `${u} unticked ${u === 1 ? "change was" : "changes were"} not saved.`,
  discarded: "Nothing was saved. To see these changes again, ask the assistant to propose them.",
  /** Discard while it is not known whether a save went through. */
  discardedUnknown:
    "These changes were set aside here, but it is not known whether the save you pressed went through. To find out, ask the assistant to show the strategy, or open it in SigmaRail Studio.",
  /** Why Save is off, directly above it: the first that applies. */
  saveOff: {
    untried: "Save is off until the value you typed has been tried. Press Enter in the field, or use Undo.",
    missing: "Save is off, because a value is missing. Enter the value marked above.",
    notNumber: "Save is off, because a value is not a number. Correct the value marked above.",
    refused: "Save is off, because a ticked change can't be made. Read the message beside that change.",
    /** The refusal names no change: the reason is under the fold, named here by its label. */
    refusedList: `Save is off, because SigmaRail refused the ticked changes. Open “${WHAT_SIGMARAIL_SAID}” above for the reason, then untick a change or ask the assistant to correct the proposal.`,
    trying: "Save is off while the changes are tried.",
    noneTicked: "No change is ticked, so there is nothing to save.",
  },
  nothingChanged: "The proposed changes leave the strategy as it is, so there is nothing to save.",
  neverSaved:
    "These changes were tried on a version of the strategy that isn't saved, so they can't be saved from this panel. Ask the assistant to save it.",
  nameUnknownNoSave:
    "The strategy's name is unknown, so Save is not offered here. Ask the assistant to save the changes.",

  lineRefusedAfterUntick:
    "This change can't be made without one you unticked. Tick that change again, or untick this one.",
  lineRefusedAfterAlter:
    "This change can't be made with the value you entered. Enter another value, or use Undo to go back to the proposed one.",
  lineRefusedOther:
    "This change can't be made with the changes that are ticked. Untick it, or ask the assistant to correct the proposal.",
  trialRefused: {
    firstTrial:
      "The proposed changes could not be tried, because one of them can't be made to this strategy. Nothing was saved. Ask the assistant to correct the proposal.",
    noLongerFits:
      "The strategy has changed since these changes were first shown, and one of them can no longer be made. Nothing was saved. Ask the assistant to propose the changes again.",
    /** The same, while it is not known whether an earlier save went through. */
    noLongerFitsUnknown:
      "The strategy has changed since you pressed Save, and one of these changes can no longer be made. It may already be in the strategy. It is not known whether your earlier save went through. Before anything is proposed again, ask the assistant to show the strategy as it is now, or open it in SigmaRail Studio.",
    shared:
      "The changes could not be tried, because this strategy is shared and can't be edited. Ask the assistant to save a copy of your own and propose the changes there.",
    legacy:
      "The changes could not be tried, because this strategy is in the older format, which can't be edited. It can still be read.",
    notFound:
      "The changes could not be tried, because SigmaRail found no strategy to apply them to. Ask the assistant which strategy it meant.",
    other:
      "The changes could not be tried, because the request was not complete. Nothing was saved. Ask the assistant to propose the changes again.",
    /** The same, while it is not known whether an earlier save went through. */
    otherUnknown: `The changes could not be tried, because the request was not complete. ${STILL_NOT_KNOWN} Before anything is proposed again, ask the assistant to show the strategy as it is now, or open it in SigmaRail Studio.`,
    /** An error came back in place of an answer: it follows in full, under `whatCameBack`. */
    request: "The changes could not be tried.",
  },
  trialNoAnswer: "The changes could not be tried, because no answer came back that this panel can read. Nothing was saved.",
  /**
   * The same, while it is not known whether an earlier save went through. `reads`: Try again can
   * still read what became of that save.
   */
  trialNoAnswerUnknown: (reads: boolean) =>
    `The changes could not be tried, because no answer came back that this panel can read. ${STILL_NOT_KNOWN} ${
      reads ? "Try again to find out." : "Try again to see what they would change now."
    }`,
  stillNotKnown: STILL_NOT_KNOWN,
  /** After a refusal that replaces the list, where there is a strategy to show. */
  stillNotKnownFindOut: `${STILL_NOT_KNOWN} To find out, ask the assistant to show the strategy, or open it in SigmaRail Studio.`,
  movedOn: `${STRATEGY_CHANGED} This is what they do to the current version.`,
  /** The same while a refusal shows the changes can't all be made on that version. */
  movedOnRefused: STRATEGY_CHANGED,
  conflict:
    "Nothing was saved, because this strategy was changed after these changes were tried. Try them again on the new version.",
  /** The same refusal while it is not known whether an earlier save went through. */
  conflictUnknown:
    "The strategy has changed since you pressed Save, and it is not known whether your changes were saved before that. Try them on the current version to see what they would change now.",
  /** Above the list after that trial, in place of the sentence that says the strategy changed. */
  movedOnUnknown:
    "This is what the changes would do to the current version. It is still not known whether your earlier save went through. A change that is already in the strategy is not listed, because saving it again would change nothing.",
  /** That trial answered with no change at all. */
  alreadyHolds:
    "The current version of the strategy already holds everything these changes would do, so there is nothing to save. It is not known whether your earlier save put them there.",
  tryAgainOnNew: "Try again on the new version",
  saveRefused: "Nothing was saved, because SigmaRail refused the save.",
  /** The same, while it is not known whether an earlier save went through. */
  saveRefusedUnknown: "SigmaRail refused this save, so it stored nothing.",
  /** The call failed, or its answer can't be read. */
  saveNoAnswer: "The save was sent, but no answer came back that says whether the changes were saved. Try again to find out.",
  /** An error came back that is not SigmaRail's own refusal, which has a code. */
  saveError: "The save was sent, and an error came back that does not say whether the changes were saved. Try again to find out.",
  /** On its own line above an error that came back, which is shown in full. Never "What SigmaRail said". */
  whatCameBack: "What came back:",
  notSavedAfterAll: "The changes were not saved. You can save them now.",
  /** The same, while it is not known whether a save before that one went through. */
  lastSaveStoredNothing: "Your last save stored nothing. You can save the changes now.",
  holdsChanges: "The strategy now holds these changes. There is nothing to save.",
  /** The same, when something was ticked, unticked or typed after Save was pressed. */
  holdsSaved: (t: number) =>
    `The strategy already holds the ${changes(t)} you saved. What you changed here after pressing Save was not saved. To make that change, ask the assistant to propose it.`,
  /** Try again after a refused save, when the trial passes. */
  triedAgain: "The changes were tried again and can still be made. Nothing has been saved yet.",
  before: "Before",
  after: "After",
} as const;
