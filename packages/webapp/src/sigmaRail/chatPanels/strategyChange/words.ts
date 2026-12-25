/**
 * Every word the strategy change panel shows, as agreed on the panel's issue. A word changes there
 * first; none is written here that isn't agreed there.
 */

const changes = (n: number) => (n === 1 ? "1 change" : `${n} changes`);

export const WORDS = {
  /** The title before any answer has given a name. */
  proposedChanges: "Proposed changes",
  /** The title when an answer came without a name. */
  nameUnknown: "Name unknown",
  /** Studio's own words for a strategy whose name is empty. */
  untitled: "Untitled strategy",
  status: { notSaved: "Not saved", saving: "Saving…", saved: "Saved", discarded: "Discarded" },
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
  whatSigmaRailSaid: "What SigmaRail said",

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
  checksNoneTicked: "Not checked, because no change is ticked.",
  cannotRunAfter:
    "With these changes the strategy can be saved, but a backtest of it is refused until its problems are fixed.",

  save: (t: number, name: string) => `Save ${changes(t)} to ${name ? `“${name}”` : "Untitled strategy"}`,
  discard: "Discard",
  noneTicked: "No change is ticked, so there is nothing to save.",
  saved: (t: number, name: string) =>
    `${changes(t)} ${t === 1 ? "was" : "were"} saved to ${name ? `“${name}”` : "Untitled strategy"}.`,
  unsaved: (u: number) => `${u} unticked ${u === 1 ? "change was" : "changes were"} not saved.`,
  discarded: "Nothing was saved. To see these changes again, ask the assistant to propose them.",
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
    shared:
      "The changes could not be tried, because this strategy is shared and can't be edited. Ask the assistant to save a copy of your own and propose the changes there.",
    legacy:
      "The changes could not be tried, because this strategy is in the older format, which can't be edited. It can still be read.",
    notFound:
      "The changes could not be tried, because SigmaRail found no strategy to apply them to. Ask the assistant which strategy it meant.",
    other:
      "The changes could not be tried, because the request was not complete. Nothing was saved. Ask the assistant to propose the changes again.",
    /** A request error with no code: the server's own sentence follows, in full. */
    request: "The changes could not be tried.",
  },
  trialNoAnswer: "The changes could not be tried, because SigmaRail did not answer. Nothing was saved.",
  movedOn:
    "The strategy has changed since these changes were first shown. This is what they do to the current version.",
  conflict:
    "Nothing was saved, because this strategy was changed after these changes were tried. Try them again on the new version.",
  tryAgainOnNew: "Try again on the new version",
  /** A request error with no code on Save: the server's own sentence follows, in full. */
  nothingSaved: "Nothing was saved.",
  saveRefused: "Nothing was saved, because SigmaRail refused the save.",
  saveNoAnswer:
    "The save did not finish, because SigmaRail did not answer. It is not known whether the changes were saved. Try again to find out.",
  notSavedAfterAll: "The changes were not saved. You can save them now.",
  holdsChanges: "The strategy now holds these changes. There is nothing to save.",
  before: "Before",
  after: "After",
} as const;
