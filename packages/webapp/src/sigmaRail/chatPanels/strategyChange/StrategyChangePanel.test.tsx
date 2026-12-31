import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrategyChangePanel } from "./StrategyChangePanel";
import { EDIT_TOOL, TRIAL_TOOL, type PanelHost, type ToolAnswer } from "./panelHost";
import {
  SAMPLE_DEPENDENCY_MESSAGE,
  SAMPLE_HASH,
  SAMPLE_LONG_NAME,
  SAMPLE_NAME,
  SAMPLE_NEWER_HASH,
  SAMPLE_OPERATIONS as OPS,
  SAMPLE_LONG_ERROR,
  SAMPLE_PERMISSION_SENTENCE,
  SAMPLE_REQUEST,
  SAMPLE_SEE_SENTENCE,
  SAMPLE_TIMED_OUT,
  SAMPLE_VALUE_MESSAGE,
  sampleHost,
  sampleTrial,
  type SampleCase,
} from "./samples";

function show(sample: SampleCase = "answers") {
  const host = sampleHost(sample);
  const request =
    sample === "neverSaved" ? { ...SAMPLE_REQUEST, irId: null, expectedHash: null, document: { name: SAMPLE_NAME } } : SAMPLE_REQUEST;
  render(<StrategyChangePanel request={request} host={host} />);
  return host;
}

/** The panel with every line shown: the list opens on its first five lines. */
async function showAll(sample: SampleCase = "answers") {
  const host = show(sample);
  await userEvent.click(await screen.findByRole("button", { name: "Show all 8 changes" }));
  return host;
}

const tools = (host: ReturnType<typeof sampleHost>) => host.calls.map((call) => call.tool);
const SAVE_ALL = 'Save 8 changes to “Momentum 20”';
const box = (name: string) => screen.getByRole("checkbox", { name });
const REMOVED = "Include: Alpha, Removed: Sell after 20 sessions.";
const FIRST_ALPHA = "Include: Alpha, Added: Buy when the close is above its 50-day average.";

describe("opening the panel", () => {
  it("runs one trial, saves nothing, and shows the name, the status, the count and the checks", async () => {
    const host = show();
    expect(screen.getByText("Trying the changes…")).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Proposed changes to Momentum 20, Not saved" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Momentum 20" })).toBeInTheDocument();
    expect(screen.getByText("8 of 8 changes ticked")).toBeInTheDocument();
    expect(screen.getByText("Can run: no before, yes after")).toBeInTheDocument();
    expect(screen.getByText("Problems: 2 before, 0 after")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
    expect(tools(host)).toEqual([TRIAL_TOOL]);
    expect(host.calls[0]!.args).toEqual({ ...requestArgs, operations: OPS });
  });

  const requestArgs = { tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH };

  it("heads the groups Settings first, then the slots by Studio's names, and shows five lines until asked", async () => {
    show();
    await screen.findByText("8 of 8 changes ticked");
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Settings", "Alpha"]);
    // Five lines under four checkboxes: one operation makes two of the changes.
    expect(screen.getAllByRole("checkbox")).toHaveLength(4);
    await userEvent.click(screen.getByRole("button", { name: "Show all 8 changes" }));
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Settings", "Alpha", "Portfolio", "Execution",
    ]);
    expect(screen.queryByRole("button", { name: "Show all 8 changes" })).toBeNull();
    expect(screen.getByRole("button", { name: "Show fewer changes", expanded: true })).toHaveFocus();
    // Seven checkboxes for eight changes: one operation makes two of them.
    expect(screen.getAllByRole("checkbox")).toHaveLength(7);
    const both = box("Include these 2 changes, which are made together");
    const item = both.closest("li")!;
    expect(both).toHaveAccessibleDescription(
      "Added: The 50-session average of the close. Risk Added: trend-stop No description is available for this change. Now: Show value",
    );
    // The line in another group carries that group's heading, under the checkbox.
    expect(within(item).getAllByRole("heading", { level: 4 }).map((h) => h.textContent)).toEqual(["Risk"]);
    expect(within(item).getByText("No description is available for this change.")).toBeInTheDocument();
    // A long value waits behind a link.
    expect(within(item).queryByText(/"id":\s*"trend-stop"/)).toBeNull();
    await userEvent.click(within(item).getByRole("button", { name: "Show value" }));
    expect(within(item).getByText(/"id":\s*"trend-stop"/)).toBeInTheDocument();
    expect(screen.getByText("Changed: Rule order")).toBeInTheDocument();
    expect(screen.getByText("limit-entry, then Market on open")).toBeInTheDocument();
  });

  it("reads a percent of equity as a percent in Was and in the field, with its words beside it", async () => {
    await showAll();
    const field = await screen.findByRole("textbox", { name: "Largest position, new value, percent of equity" });
    expect(field).toHaveValue("8");
    const line = field.closest("li")!;
    expect(within(line).getByText("10% of equity")).toBeInTheDocument();
    expect(within(line).getByText("% of equity")).toBeInTheDocument();
    expect(within(line).queryByText(/share of equity/)).toBeNull();
  });
});

describe("unticking and altering", () => {
  it("tries the ticked changes again and keeps the unticked line in place", async () => {
    const host = await showAll();
    await userEvent.click(await screen.findByRole("checkbox", { name: REMOVED }));
    expect(await screen.findByText("7 of 8 changes ticked")).toBeInTheDocument();
    expect(box(REMOVED)).not.toBeChecked();
    expect(screen.getByText("Can run: no before, no after")).toBeInTheDocument();
    expect(
      screen.getByText("With these changes the strategy can be saved, but a backtest of it is refused until its problems are fixed."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: 'Save 7 changes to “Momentum 20”' })).toBeEnabled();
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL]);
    expect(host.calls[1]!.args.operations).toEqual([OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]]);
  });

  it("shows the server's refusal beside the change that needs the unticked one, and takes Save away", async () => {
    show();
    await userEvent.click(await screen.findByRole("checkbox", { name: FIRST_ALPHA }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This change can't be made without one you unticked. Tick that change again, or untick this one.");
    expect(alert.closest("li")).toHaveTextContent("Added: Buy more when the close is a 20-session high.");
    // The server's own message waits behind a link that says whether it is open.
    expect(within(alert).queryByText(SAMPLE_DEPENDENCY_MESSAGE)).toBeNull();
    await userEvent.click(within(alert).getByRole("button", { name: "What SigmaRail said", expanded: false }));
    expect(within(alert).getByRole("button", { name: "What SigmaRail said", expanded: true })).toHaveFocus();
    expect(within(alert).getByText(SAMPLE_DEPENDENCY_MESSAGE)).toBeInTheDocument();
    expect(screen.getByText("Not checked, because a ticked change can't be made.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Save 7 changes/ })).toBeDisabled();
  });

  it("sends a typed 7 back as 0.07 in the one operation, and offers Undo with the proposed value", async () => {
    const host = await showAll();
    const field = await screen.findByRole("textbox", { name: "Largest position, new value, percent of equity" });
    await userEvent.clear(field);
    await userEvent.type(field, "7{Enter}");
    expect(await screen.findByText("You changed this. Proposed: 8% of equity.")).toBeInTheDocument();
    expect(host.calls[1]!.args.operations).toEqual([
      OPS[0], OPS[1], OPS[2], OPS[3], { op: "set_allocation", field: "max_weight", value: 0.07 }, OPS[5], OPS[6],
    ]);
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL]);
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(host.calls).toHaveLength(3));
    expect(host.calls[2]!.args.operations).toEqual(OPS);
  });

  it("shows a refusal of the typed value beside it, and tries nothing for an emptied field", async () => {
    const host = await showAll();
    const field = await screen.findByRole("textbox", { name: "Largest position, new value, percent of equity" });
    await userEvent.clear(field);
    await userEvent.type(field, "250{Enter}");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This change can't be made with the value you entered. Enter another value, or use Undo to go back to the proposed one.",
    );
    await userEvent.click(within(alert).getByRole("button", { name: "What SigmaRail said" }));
    expect(within(alert).getByText(SAMPLE_VALUE_MESSAGE)).toBeInTheDocument();
    expect(alert.closest("li")).toHaveTextContent("Changed: Largest position");
    await userEvent.clear(field);
    await userEvent.tab();
    expect(await screen.findByText("Enter a value, or untick this change.")).toBeInTheDocument();
    expect(host.calls).toHaveLength(2);
    expect(screen.getByRole("button", { name: /^Save/ })).toBeDisabled();
  });
});

describe("saving and discarding", () => {
  it("sends only the ticked operations with the trial's hash, and only when Save is pressed", async () => {
    const host = await showAll();
    await userEvent.click(await screen.findByRole("checkbox", { name: REMOVED }));
    await userEvent.click(await screen.findByRole("button", { name: 'Save 7 changes to “Momentum 20”' }));
    expect(await screen.findByText('7 changes were saved to “Momentum 20”.')).toBeInTheDocument();
    expect(screen.getByText("1 unticked change was not saved.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL, EDIT_TOOL]);
    expect(host.calls[2]!.args).toEqual({
      tenantContext: "sample-workspace",
      irId: "sample-strategy",
      expectedHash: SAMPLE_HASH,
      operations: [OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]],
    });
    expect(host.reports.at(-1)).toEqual({
      status: "saved",
      tickedOperations: [OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]],
      proposedOperations: 7,
      strategyHash: `${SAMPLE_HASH}+0.1.2.4.5.6`,
    });
  });

  it("sends nothing on Discard", async () => {
    const host = show();
    await userEvent.click(await screen.findByRole("button", { name: "Discard" }));
    expect(screen.getByText("Nothing was saved. To see these changes again, ask the assistant to propose them.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(tools(host)).toEqual([TRIAL_TOOL]);
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Discarded" })).toBeInTheDocument();
    expect(host.reports.at(-1)).toEqual({
      status: "discarded", tickedOperations: [], proposedOperations: 7, strategyHash: null,
    });
  });

  it("offers no Save for changes tried on a version that isn't saved", async () => {
    const host = show("neverSaved");
    expect(
      await screen.findByText(
        "These changes were tried on a version of the strategy that isn't saved, so they can't be saved from this panel. Ask the assistant to save it.",
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button").filter((b) => /Save/.test(b.textContent ?? ""))).toEqual([]);
    expect(screen.getByRole("button", { name: "Discard" })).toBeInTheDocument();
    expect(tools(host)).toEqual([TRIAL_TOOL]);
  });

  it("names an empty name in Studio's words and still offers Save", async () => {
    show("emptyName");
    expect(await screen.findByRole("heading", { name: "Untitled strategy" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save 8 changes to Untitled strategy" })).toBeEnabled();
  });

  it("says nothing was saved when the strategy changed in between, and tries again on the new version", async () => {
    const host = show("saveConflict");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Nothing was saved, because this strategy was changed after these changes were tried. Try them again on the new version.",
    );
    await userEvent.click(screen.getByRole("button", { name: "Try again on the new version" }));
    expect(
      await screen.findByText("The strategy has changed since these changes were first shown. This is what they do to the current version."),
    ).toBeInTheDocument();
    expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL, TRIAL_TOOL]);
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });


  it("after a save that got no answer, finds out by a trial: the changes were not saved", async () => {
    const host = show("saveNoAnswer");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The save was sent, but no answer came back that says whether the changes were saved. Try again to find out.",
    );
    expect(screen.queryByRole("button", { name: SAVE_ALL })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The changes were not saved. You can save them now.")).toBeInTheDocument();
    expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL, TRIAL_TOOL]);
    expect(host.calls[2]!.args.expectedHash).toBe(SAMPLE_HASH);
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });

  it("after a save that got no answer, says the strategy holds the changes, with the status Saved and focus on the sentence", async () => {
    const host = show("saveLandedUnseen");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("region", { name: "Proposed changes to Momentum 20, Save not confirmed" })).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The strategy now holds these changes. There is nothing to save.")).toHaveFocus();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
    expect(screen.getByText("Saved")).toBeInTheDocument();
    expect(screen.queryByText("Not saved")).toBeNull();
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
    // Nothing more can be changed here, so the panel no longer says how to.
    expect(screen.queryByRole("button", { name: "?" })).toBeNull();
    expect(screen.queryByText(/To change the proposal in words/)).toBeNull();
    expect(host.reports.at(-1)).toMatchObject({ status: "holds_changes" });
  });
});

describe("a save that comes back as an error", () => {
  const ERROR = "The save was sent, and an error came back that does not say whether the changes were saved. Try again to find out.";
  const paragraphs = (box: HTMLElement) => within(box).getAllByText(/./).map((each) => each.textContent);

  it("is a save not confirmed, with the error in full under its own label and no Save", async () => {
    const host = show("saveError");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    const alert = await screen.findByRole("alert");
    expect(paragraphs(alert)).toEqual([ERROR, "What came back:", SAMPLE_PERMISSION_SENTENCE]);
    expect(screen.queryByText("What SigmaRail said")).toBeNull();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Save not confirmed" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: SAVE_ALL })).toBeNull();
    expect(host.reports.at(-1)).toMatchObject({ status: "save_not_confirmed", strategyHash: null });
  });

  it("reads what became of it by a trial that answers, and keeps the error below the result", async () => {
    const host = show("saveError");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    const found = await screen.findByText("The changes were not saved. You can save them now.");
    expect(paragraphs(found.parentElement!)).toEqual([
      "The changes were not saved. You can save them now.",
      "What came back:",
      SAMPLE_PERMISSION_SENTENCE,
    ]);
    expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL, TRIAL_TOOL]);
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Not saved" })).toBeInTheDocument();
    expect(host.reports.at(-1)).toMatchObject({ status: "not_saved", strategyHash: null });
    // Save is offered again; pressing it takes the old error off the screen until the new answer.
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    expect(paragraphs(await screen.findByRole("alert"))).toEqual([ERROR, "What came back:", SAMPLE_PERMISSION_SENTENCE]);
    expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL, TRIAL_TOOL, EDIT_TOOL]);
  });

  it("says the strategy holds the changes when the trial finds the hash stored", async () => {
    const host = show("saveErrorLanded");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(paragraphs(await screen.findByRole("alert"))).toEqual([ERROR, "What came back:", SAMPLE_TIMED_OUT]);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The strategy now holds these changes. There is nothing to save.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
    expect(screen.queryByText("What came back:")).toBeNull();
    expect(host.reports.at(-1)).toEqual({
      status: "holds_changes",
      tickedOperations: OPS,
      proposedOperations: 7,
      strategyHash: (sampleTrial(OPS, SAMPLE_HASH) as { after_hash: string }).after_hash,
    });
  });

  it("shows an error of 300 characters with no spaces in full, broken to the panel's width", async () => {
    show("saveErrorLong");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    const shown = await screen.findByText(SAMPLE_LONG_ERROR);
    expect(SAMPLE_LONG_ERROR).toHaveLength(300);
    expect(shown).toHaveClass("break-words");
    expect(shown.previousElementSibling).toHaveTextContent("What came back:");
  });

  it("shows no label when the error that came back has no text", async () => {
    const host = sampleHost("answers");
    const callTool: PanelHost["callTool"] = (tool, args) =>
      tool === EDIT_TOOL ? Promise.resolve<ToolAnswer>({ kind: "error", message: "" }) : host.callTool(tool, args);
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={{ ...host, callTool }} />);
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(paragraphs(await screen.findByRole("alert"))).toEqual([ERROR]);
  });
});

describe("a trial that fails", () => {
  it("is shown in place of the list, never as no change", async () => {
    show("trialNoAnswer");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The changes could not be tried, because no answer came back that this panel can read. Nothing was saved.",
    );
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Discard" })).toBeInTheDocument();
  });

  it("gives a shared strategy its own sentence, the server's message folded, and Discard only", async () => {
    show("sharedStrategy");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "The changes could not be tried, because this strategy is shared and can't be edited. Ask the assistant to save a copy of your own and propose the changes there.",
    );
    expect(within(alert).getByText("What SigmaRail said")).toBeInTheDocument();
    // One link and one button: nothing here tries or saves.
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["What SigmaRail said", "Discard"]);
  });

  it("shows a permission refusal as the server's sentence in full, with Try again", async () => {
    show("trialNotAllowed");
    const alert = await screen.findByRole("alert");
    expect(within(alert).getAllByText(/./).map((each) => each.textContent)).toEqual([
      "The changes could not be tried.",
      "What came back:",
      SAMPLE_SEE_SENTENCE,
    ]);
    expect(within(alert).queryByText("What SigmaRail said")).toBeNull();
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Try again", "Discard"]);
  });
});

describe("what the review and the design check found", () => {
  const FIELD = "Largest position, new value, percent of equity";
  const MOVED = "The strategy has changed since these changes were first shown. This is what they do to the current version.";
  const SAVED = "8 changes were saved to “Momentum 20”.";
  /** The sample app, but its trials from the `from`-th on are answered by `answer`. */
  async function hostRefusing(from: number, value: unknown) {
    const host = sampleHost("answers");
    let trials = 0;
    const callTool: PanelHost["callTool"] = (tool, args) => {
      if (tool === TRIAL_TOOL && ++trials >= from) {
        host.calls.push({ tool, args });
        return Promise.resolve({ kind: "answer", value });
      }
      return host.callTool(tool, args);
    };
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={{ ...host, callTool }} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show all 8 changes" }));
    return host;
  }

  it("offers no Save while a field holds text that was not tried, then saves what the field shows", async () => {
    const host = await showAll();
    const field = await screen.findByRole("textbox", { name: FIELD });
    fireEvent.change(field, { target: { value: "7" } });
    expect(field).toHaveValue("7");
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    expect(tools(host)).toEqual([TRIAL_TOOL]);
    fireEvent.keyDown(field, { key: "Enter" });
    expect(await screen.findByText("You changed this. Proposed: 8% of equity.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByText(SAVED)).toBeInTheDocument();
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL, EDIT_TOOL]);
    expect((host.calls[2]!.args.operations as unknown[])[4]).toEqual({ op: "set_allocation", field: "max_weight", value: 0.07 });
  });

  it("restores what a field held on Escape, and Save comes back", async () => {
    await showAll();
    const field = await screen.findByRole("textbox", { name: FIELD });
    fireEvent.change(field, { target: { value: "7" } });
    fireEvent.keyDown(field, { key: "Escape" });
    expect(field).toHaveValue("8");
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });

  it("sends one save for one press when the chat app hands over a new host object meanwhile", async () => {
    const sent: string[] = [];
    const base = sampleHost("answers");
    const release: ((answer: ToolAnswer) => void)[] = [];
    const make = (): PanelHost => ({
      callTool: (tool, args) => {
        sent.push(tool);
        return tool === EDIT_TOOL ? new Promise((resolve) => release.push(resolve)) : base.callTool(tool, args);
      },
      tellAssistant: () => undefined,
    });
    const { rerender } = render(<StrategyChangePanel request={SAMPLE_REQUEST} host={make()} />);
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    rerender(<StrategyChangePanel request={SAMPLE_REQUEST} host={make()} />);
    await act(async () => undefined);
    expect(sent).toEqual([TRIAL_TOOL, EDIT_TOOL]);
    await act(async () => release[0]!({ kind: "answer", value: { ok: true, irContentHash: "h" } }));
    expect(screen.getByText(SAVED)).toBeInTheDocument();
  });

  it("moves focus to the sentence above the list after Try again on the new version, never to Save", async () => {
    show("saveConflict");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    // After a refused save, focus is on the sentence that says so.
    expect((await screen.findByRole("alert")).contains(document.activeElement)).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Try again on the new version" }));
    expect(await screen.findByText(MOVED)).toHaveFocus();
    await waitFor(() => expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled());
    expect(screen.getByText(MOVED)).toHaveFocus();
    expect(screen.getByRole("button", { name: SAVE_ALL })).not.toHaveFocus();
  });

  it("moves focus to the saved sentence after Save, and draws an altered value as words", async () => {
    await showAll();
    const field = await screen.findByRole("textbox", { name: FIELD });
    await userEvent.clear(field);
    await userEvent.type(field, "7{Enter}");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect((await screen.findByText(SAVED)).parentElement).toHaveFocus();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("7% of equity")).toBeInTheDocument();
    expect(screen.getByText("You changed this. Proposed: 8% of equity.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("moves focus to the sentence after a save with no answer, and after Try again", async () => {
    show("saveNoAnswer");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("alert")).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The changes were not saved. You can save them now.")).toHaveFocus();
  });

  it("moves focus to the field after Undo", async () => {
    await showAll();
    const field = await screen.findByRole("textbox", { name: FIELD });
    await userEvent.clear(field);
    await userEvent.type(field, "7{Enter}");
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(screen.getByRole("textbox", { name: FIELD })).toHaveFocus();
    expect(screen.getByRole("textbox", { name: FIELD })).toHaveValue("8");
  });

  it("folds the list back with Show fewer changes, keeping a line with a refusal", async () => {
    await showAll();
    await userEvent.click(await screen.findByRole("checkbox", { name: REMOVED }));
    await screen.findByText("7 of 8 changes ticked");
    await userEvent.click(screen.getByRole("button", { name: "Show fewer changes" }));
    expect(screen.getAllByRole("checkbox")).toHaveLength(4);
    expect(screen.getByRole("button", { name: "Show all 8 changes", expanded: false })).toHaveFocus();
  });

  it("offers no Show all when one checkbox already shows every line, and heads each line by its own group", async () => {
    show("noLinks");
    const all = await screen.findByRole("checkbox", { name: "Include these 8 changes, which are made together" });
    expect(screen.queryByRole("button", { name: /^Show (all|fewer)/ })).toBeNull();
    expect(screen.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Settings"]);
    expect(within(all.closest("li")!).getAllByRole("heading", { level: 4 }).map((h) => h.textContent)).toEqual([
      "Alpha", "Portfolio", "Risk", "Execution",
    ]);
  });

  it("shows how many requirements are not met, and never their identifiers", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: "More", expanded: false }));
    expect(screen.getByText("Requirements not met: 1 before, 1 after")).toBeInTheDocument();
    expect(screen.getByText("A requirement that isn't met never blocks a save or a run.")).toBeInTheDocument();
    expect(screen.queryByText(/sample_/)).toBeNull();
  });

  it("offers no Save when the answer has no name", async () => {
    show("nameUnknown");
    expect(await screen.findByRole("heading", { name: "Name unknown" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Proposed changes, Not saved" })).toBeInTheDocument();
    expect(
      screen.getByText("The strategy's name is unknown, so Save is not offered here. Ask the assistant to save the changes."),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("button").filter((b) => /Save/.test(b.textContent ?? ""))).toEqual([]);
    expect(screen.getByRole("button", { name: "Discard" })).toBeInTheDocument();
  });

  it("is titled Proposed changes until a name has arrived", async () => {
    show("waiting");
    expect(screen.getByRole("heading", { level: 2, name: "Proposed changes" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Proposed changes" })).toBeInTheDocument();
  });

  it("is titled Proposed changes when the first trial is refused", async () => {
    show("sharedStrategy");
    await screen.findByRole("alert");
    expect(screen.getByRole("heading", { level: 2, name: "Proposed changes" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Proposed changes, Not saved" })).toBeInTheDocument();
  });

  it("says a number field holds something other than a number, tied to the field, with Undo", async () => {
    const host = await showAll();
    const field = await screen.findByRole("textbox", { name: FIELD });
    await userEvent.clear(field);
    await userEvent.type(field, "abc{Enter}");
    expect(field).toBeInvalid();
    expect(field).toHaveAccessibleDescription("Enter a number, or untick this change.");
    expect(tools(host)).toEqual([TRIAL_TOOL]);
    await userEvent.clear(field);
    await userEvent.tab();
    expect(field).toHaveAccessibleDescription("Enter a value, or untick this change.");
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(field).toHaveValue("8");
    expect(field).toBeValid();
    expect(field).toHaveFocus();
  });

  it("shows a refusal after a tick with its own sentence, beside the change it names", async () => {
    await hostRefusing(3, { ok: false, code: "invalid_edit", message: "Sample refusal: the rule is gone.", index: 3 });
    await userEvent.click(await screen.findByRole("checkbox", { name: REMOVED }));
    await screen.findByText("7 of 8 changes ticked");
    await userEvent.click(screen.getByRole("checkbox", { name: REMOVED }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "This change can't be made with the changes that are ticked. Untick it, or ask the assistant to correct the proposal.",
    );
    expect(alert.closest("li")).toHaveTextContent("Removed: Sell after 20 sessions.");
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeDisabled();
  });

  it("keeps the list when a refusal names no change, so the unticked one can be ticked again", async () => {
    const host = await hostRefusing(2, { ok: false, code: "invalid_edit", message: "Sample refusal: no operation named." });
    await userEvent.click(await screen.findByRole("checkbox", { name: REMOVED }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/^Not checked, because SigmaRail refused the ticked changes\.What SigmaRail said/);
    expect(within(alert).getByText("What SigmaRail said")).toBeInTheDocument();
    // The sentence above Save names the fold by its label.
    const off = "Save is off, because SigmaRail refused the ticked changes. Open “What SigmaRail said” above for the reason, then untick a change or ask the assistant to correct the proposal.";
    expect(screen.getByRole("button", { name: /^Save 7 changes/ })).toHaveAccessibleDescription(off);
    expect(off).toContain(`“${within(alert).getByText("What SigmaRail said").textContent}”`);
    expect(screen.queryByText(/a ticked change can't be made/)).toBeNull();
    expect(screen.getAllByRole("checkbox")).toHaveLength(7);
    expect(box(REMOVED)).not.toBeChecked();
    expect(screen.getByRole("button", { name: /^Save 7 changes/ })).toBeDisabled();
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL]);
  });

  it("says a proposal with no operations leaves the strategy as it is, and tries nothing", () => {
    const host = sampleHost();
    render(<StrategyChangePanel request={{ ...SAMPLE_REQUEST, operations: [] }} host={host} />);
    expect(screen.getByText("The proposed changes leave the strategy as it is, so there is nothing to save.")).toBeInTheDocument();
    expect(host.calls).toEqual([]);
  });
});

describe("while it is not known whether a save went through", () => {
  const NOT_KNOWN =
    "The save was sent, but no answer came back that says whether the changes were saved. Try again to find out.";
  const NOT_CONFIRMED = "Proposed changes to Momentum 20, Save not confirmed";
  const NONE = "No change is ticked, so there is nothing to save.";
  const lose = async (sample: SampleCase) => {
    const host = await showAll(sample);
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("alert")).toHaveTextContent(NOT_KNOWN);
    return host;
  };
  /** Lost, then found changed by someone else. */
  const loseAndFindChanged = async (sample: SampleCase) => {
    const host = await lose(sample);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await screen.findByRole("button", { name: "Try again on the new version" });
    return host;
  };
  const untickAll = async () => {
    for (let at = 0; at < 7; at += 1) await userEvent.click(screen.getAllByRole("checkbox")[at]!);
    await waitFor(() => expect(screen.getByText("0 of 8 changes ticked")).toBeInTheDocument());
  };

  it("does not say nothing was saved on Discard, reads nothing, and tells the assistant", async () => {
    const host = await lose("saveNoAnswer");
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(
      screen.getByText(
        "These changes were set aside here, but it is not known whether the save you pressed went through. To find out, ask the assistant to show the strategy, or open it in SigmaRail Studio.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
    expect(screen.queryByText(/Nothing was saved/)).toBeNull();
    expect(screen.queryByText("Discarded")).toBeNull();
    expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL]);
    expect(host.reports.at(-1)).toEqual({
      status: "save_not_confirmed", tickedOperations: [], proposedOperations: 7, strategyHash: null,
    });
  });

  it("keeps the sentence and Try again when every change is unticked, and reads the result with what the save sent", async () => {
    // No trial is answered while the changes are unticked, so nothing has read what became of the save.
    const host = sampleHost("saveNoAnswer");
    let held = false;
    const callTool: PanelHost["callTool"] = (tool, args) =>
      held && tool === TRIAL_TOOL ? new Promise<ToolAnswer>(() => undefined) : host.callTool(tool, args);
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={{ ...host, callTool }} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show all 8 changes" }));
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("alert")).toHaveTextContent(NOT_KNOWN);
    held = true;
    await untickAll();
    held = false;
    expect(screen.getByText(NOT_KNOWN)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
    expect(screen.queryByText(NONE)).toBeNull();
    expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull();
    const before = host.calls.length;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The changes were not saved. You can save them now.")).toBeInTheDocument();
    expect(host.calls).toHaveLength(before + 1);
    expect(host.calls.at(-1)).toEqual({
      tool: TRIAL_TOOL,
      args: { tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH, operations: OPS },
    });
    // The person's ticks are as they left them, and now the panel says why Save is off.
    expect(screen.getAllByRole("checkbox").filter((each) => (each as HTMLInputElement).checked)).toHaveLength(0);
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Not saved" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toHaveAccessibleDescription(NONE);
  });

  it("keeps the sentence and Try again when a field is emptied, with the field's own message", async () => {
    await lose("saveNoAnswer");
    const field = screen.getByRole("textbox", { name: "Largest position, new value, percent of equity" });
    await userEvent.clear(field);
    await userEvent.tab();
    expect(await screen.findByText("Enter a value, or untick this change.")).toBeInTheDocument();
    expect(screen.getByText(NOT_KNOWN)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull();
    expect(screen.queryByText(/^Save is off/)).toBeNull();
  });

  it("says a change by someone else leaves the save not known, then shows what the changes would do now", async () => {
    const host = await loseAndFindChanged("saveLostAndChanged");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The strategy has changed since you pressed Save, and it is not known whether your changes were saved before that. Try them on the current version to see what they would change now.",
    );
    expect(screen.queryByText(/Nothing was saved/)).toBeNull();
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
    expect(host.reports.at(-1)).toMatchObject({ status: "save_not_confirmed", strategyHash: null });
    await userEvent.click(screen.getByRole("button", { name: "Try again on the new version" }));
    expect(
      await screen.findByText(
        "This is what the changes would do to the current version. It is still not known whether your earlier save went through. A change that is already in the strategy is not listed, because saving it again would change nothing.",
      ),
    ).toHaveFocus();
    await waitFor(() => expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled());
    expect(screen.queryByText("The changes were not saved. You can save them now.")).toBeNull();
    expect(screen.queryByText(/has changed since these changes were first shown/)).toBeNull();
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
    // Saving on the new version settles it.
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
    expect(host.reports.at(-1)).toMatchObject({ status: "saved" });
  });

  it("says what was saved when a change was unticked after Save was pressed and the save had landed", async () => {
    const host = await lose("saveLandedUnseen");
    await userEvent.click(screen.getByRole("checkbox", { name: REMOVED }));
    expect(
      await screen.findByText(
        "The strategy already holds the 8 changes you saved. What you changed here after pressing Save was not saved. To make that change, ask the assistant to propose it.",
      ),
    ).toHaveFocus();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
    // The list shows what the strategy holds: the change is ticked again, and locked.
    expect(box(REMOVED)).toBeChecked();
    expect(box(REMOVED)).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
    expect(host.reports.at(-1)).toEqual({
      status: "holds_changes", tickedOperations: OPS, proposedOperations: 7, strategyHash: `${SAMPLE_HASH}+0.1.2.3.4.5.6`,
    });
  });

  it("says the same when a value was typed after Save was pressed", async () => {
    await lose("saveLandedUnseen");
    const field = screen.getByRole("textbox", { name: "Largest position, new value, percent of equity" });
    await userEvent.clear(field);
    await userEvent.type(field, "7{Enter}");
    expect(await screen.findByText(/^The strategy already holds the 8 changes you saved\./)).toHaveFocus();
    expect(screen.getByText("8% of equity")).toBeInTheDocument();
    expect(screen.queryByText("7% of equity")).toBeNull();
  });

  it("says a change that no longer fits may already be in the strategy, and offers Discard only", async () => {
    const host = await loseAndFindChanged("saveLostAndNoLongerFits");
    await userEvent.click(screen.getByRole("button", { name: "Try again on the new version" }));
    await screen.findByText(/one of these changes can no longer be made/);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      "The strategy has changed since you pressed Save, and one of these changes can no longer be made. It may already be in the strategy. It is not known whether your earlier save went through. Before anything is proposed again, ask the assistant to show the strategy as it is now, or open it in SigmaRail Studio.",
    );
    expect(alert.closest("li")).toHaveTextContent("Removed: Sell after 20 sessions.");
    expect(alert).toHaveFocus();
    // The trial was refused, so nothing here shows what the changes would do to the current version.
    expect(screen.queryByText(/^This is what the changes would do to the current version/)).toBeNull();
    expect(screen.queryByText(/Nothing was saved/)).toBeNull();
    expect(screen.queryByText(/Ask the assistant to propose the changes again/)).toBeNull();
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Save/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /^Try again/ })).toBeNull();
    expect(host.reports.at(-1)).toMatchObject({ status: "save_not_confirmed", strategyHash: null });
    await userEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(screen.getByText(/^These changes were set aside here, but it is not known whether the save you pressed went through\./)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing was saved/)).toBeNull();
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
  });

  it("says the current version already holds every change, with no status and nothing to press", async () => {
    const host = await loseAndFindChanged("saveLostAndAlreadyIn");
    await userEvent.click(screen.getByRole("button", { name: "Try again on the new version" }));
    expect(
      await screen.findByText(
        "The current version of the strategy already holds everything these changes would do, so there is nothing to save. It is not known whether your earlier save put them there.",
      ),
    ).toHaveFocus();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20" })).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByText(/^Can run/)).toBeNull();
    for (const word of ["Saved", "Not saved", "Save not confirmed", "Discarded"]) expect(screen.queryByText(word)).toBeNull();
    // Neither saved nor discarded: the version holds the changes, and how they got there is not known.
    expect(host.reports.at(-1)).toEqual({
      status: "holds_changes", tickedOperations: OPS, proposedOperations: 7, strategyHash: null,
    });
  });
});

describe("a Save that is off, and what else the second check found", () => {
  const FIELD = "Largest position, new value, percent of equity";
  const saveButton = () => screen.getByRole("button", { name: /^Save( \d changes? to|$)/ });

  it("says why directly above the button and as its description: the first reason that applies", async () => {
    // The second trial never answers, so the panel stays on "tried".
    const host = sampleHost("answers");
    let trials = 0;
    const callTool: PanelHost["callTool"] = (tool, args) =>
      tool === TRIAL_TOOL && ++trials === 2 ? new Promise<ToolAnswer>(() => undefined) : host.callTool(tool, args);
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={{ ...host, callTool }} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show all 8 changes" }));
    expect(saveButton()).toBeEnabled();
    expect(saveButton()).not.toHaveAccessibleDescription();
    expect(screen.queryByText(/^Save is off/)).toBeNull();
    await userEvent.type(screen.getByRole("textbox", { name: FIELD }), "5");
    const untried = "Save is off until the value you typed has been tried. Press Enter in the field, or use Undo.";
    expect(saveButton()).toBeDisabled();
    expect(saveButton()).toHaveAccessibleDescription(untried);
    expect(screen.getByText(untried).nextElementSibling).toBe(saveButton());
    // Trying the typed value starts the trial that never answers.
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(saveButton()).toHaveAccessibleDescription("Save is off while the changes are tried."));
    // A value typed meanwhile comes first.
    await userEvent.type(screen.getByRole("textbox", { name: FIELD }), "1");
    expect(saveButton()).toHaveAccessibleDescription(untried);
  });

  it("says a value is not a number before it says a change can't be made, and that none is ticked last", async () => {
    await showAll();
    await userEvent.click(screen.getByRole("checkbox", { name: FIRST_ALPHA }));
    await screen.findByRole("alert");
    const refused = "Save is off, because a ticked change can't be made. Read the message beside that change.";
    expect(saveButton()).toHaveAccessibleDescription(refused);
    expect(screen.getByText(refused).nextElementSibling).toBe(saveButton());
    const field = screen.getByRole("textbox", { name: FIELD });
    await userEvent.clear(field);
    await userEvent.type(field, "abc{Enter}");
    await waitFor(() =>
      expect(saveButton()).toHaveAccessibleDescription("Save is off, because a value is not a number. Correct the value marked above."),
    );
    expect(screen.queryByText(refused)).toBeNull();
    // An emptied field is a missing value, and comes before one that is not a number.
    await userEvent.clear(field);
    await userEvent.tab();
    const missing = "Save is off, because a value is missing. Enter the value marked above.";
    await waitFor(() => expect(saveButton()).toHaveAccessibleDescription(missing));
    expect(screen.getByText(missing).nextElementSibling).toBe(saveButton());
    expect(saveButton()).toHaveTextContent(/^Save 7 changes to “Momentum 20”$/);
    await userEvent.type(field, "abc{Enter}");
    for (const each of screen.getAllByRole("checkbox")) if ((each as HTMLInputElement).checked) await userEvent.click(each);
    await waitFor(() => expect(saveButton()).toHaveAccessibleDescription("No change is ticked, so there is nothing to save."));
    // With nothing ticked the button names no count.
    expect(saveButton()).toHaveTextContent(/^Save$/);
    expect(saveButton()).toBeDisabled();
    expect(screen.getAllByText("No change is ticked, so there is nothing to save.")).toHaveLength(1);
  });

  it("says the changes can still be made after Try again on a refused save, and puts focus there", async () => {
    show("saveRefused");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The changes were tried again and can still be made. Nothing has been saved yet.")).toHaveFocus();
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });

  it("does not show the old version's checks after a save found the strategy changed", async () => {
    show("saveConflict");
    expect(await screen.findByText(/^Can run:/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    await screen.findByRole("button", { name: "Try again on the new version" });
    expect(screen.queryByText(/^Can run:/)).toBeNull();
    expect(screen.queryByText(/^Problems:/)).toBeNull();
  });

  it("no longer says how to change the proposal once it is saved", async () => {
    show();
    expect(await screen.findByRole("button", { name: "?" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: SAVE_ALL }));
    await screen.findByRole("region", { name: "Proposed changes to Momentum 20, Saved" });
    expect(screen.queryByRole("button", { name: "?" })).toBeNull();
    expect(screen.queryByText(/To change the proposal in words/)).toBeNull();
  });

  it("lays the Show all link over the press area of the checkbox above it", async () => {
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={sampleHost("answers")} />);
    const link = await screen.findByRole("button", { name: "Show all 8 changes" });
    // The checkbox's press area is positioned; a positioned box later in the page lies over it.
    expect(screen.getAllByRole("checkbox").at(-1)!.closest("label")).toHaveClass("relative", "before:absolute", "before:h-11");
    expect(link.parentElement).toHaveClass("relative");
  });

  it("gives the value field a press area 44 points high", async () => {
    await showAll();
    expect(screen.getByRole("textbox", { name: FIELD })).toHaveClass("h-11");
  });

  it("shows a long strategy name whole, in the title and on Save", async () => {
    show("longName");
    expect(await screen.findByRole("heading", { name: SAMPLE_LONG_NAME })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: `Save 8 changes to “${SAMPLE_LONG_NAME}”` })).toBeEnabled();
    expect(screen.getByRole("region", { name: `Proposed changes to ${SAMPLE_LONG_NAME}, Not saved` })).toBeInTheDocument();
  });

  it("reads Saving until a slow save answers, with nothing to press twice", async () => {
    jest.useFakeTimers();
    try {
      const user = userEvent.setup({ advanceTimers: jest.advanceTimersByTime });
      const host = show("saveSlow");
      await user.click(await screen.findByRole("button", { name: SAVE_ALL }));
      expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Saving…" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: SAVE_ALL })).toBeDisabled();
      expect(screen.getByRole("button", { name: "Discard" })).toBeDisabled();
      await act(async () => {
        jest.advanceTimersByTime(3999);
      });
      expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20, Saving…" })).toBeInTheDocument();
      await act(async () => {
        jest.advanceTimersByTime(1);
      });
      expect(await screen.findByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
      expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL]);
    } finally {
      jest.useRealTimers();
    }
  });
});

describe("while an earlier save is not confirmed: what the last check found", () => {
  const LOST =
    "The save was sent, but no answer came back that says whether the changes were saved. Try again to find out.";
  const LOST_WITH_ERROR =
    "The save was sent, and an error came back that does not say whether the changes were saved. Try again to find out.";
  const STILL = "It is still not known whether your earlier save went through.";
  const FIND_OUT = `${STILL} To find out, ask the assistant to show the strategy, or open it in SigmaRail Studio.`;
  const ABOVE =
    "This is what the changes would do to the current version. It is still not known whether your earlier save went through. A change that is already in the strategy is not listed, because saving it again would change nothing.";
  const INCOMPLETE = `The changes could not be tried, because the request was not complete. ${STILL} Before anything is proposed again, ask the assistant to show the strategy as it is now, or open it in SigmaRail Studio.`;
  const NO_ANSWER = `The changes could not be tried, because no answer came back that this panel can read. ${STILL}`;
  const NOT_CONFIRMED = "Proposed changes to Momentum 20, Save not confirmed";
  /** The sentences agreed earlier that say the save is not known in their own words. */
  const OWN_WORDS = [
    LOST,
    "These changes were set aside here, but it is not known whether the save you pressed went through.",
    "The strategy has changed since you pressed Save, and it is not known whether your changes were saved before that.",
    "It may already be in the strategy. It is not known whether your earlier save went through.",
    LOST_WITH_ERROR,
  ];
  const NOTHING_SAVED = ["Nothing was saved", "were not saved", "Not saved", "Nothing has been saved"];
  const text = () => screen.getByTestId("strategy-change-panel").textContent ?? "";
  const times = (sentence: string) => text().split(sentence).length - 1;
  /** The status reads Save not confirmed, nothing says nothing was saved, and the sentence is there once. */
  const saidOnce = () => {
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
    for (const words of NOTHING_SAVED) expect(text()).not.toContain(words);
    expect(times(STILL)).toBe(1);
    expect(facts()).toBe(1);
  };
  /** How often the panel says a save is not known, in any of the agreed wordings. */
  const facts = () => (text().match(/not known whether|says? whether/gi) ?? []).length;
  const noAnswer = () => Promise.reject<ToolAnswer>(new Error("no answer"));
  const answers = (value: unknown) => () => Promise.resolve<ToolAnswer>({ kind: "answer", value });

  /** The sample host, with the next trials or saves answered as a test says. */
  async function scripted(sample: SampleCase) {
    const host = sampleHost(sample);
    const next: { trial: (() => Promise<ToolAnswer>) | null; save: (() => Promise<ToolAnswer>) | null } = { trial: null, save: null };
    const callTool: PanelHost["callTool"] = (tool, args) => {
      const instead = tool === TRIAL_TOOL ? next.trial : next.save;
      if (!instead) return host.callTool(tool, args);
      host.calls.push({ tool, args });
      return instead();
    };
    render(<StrategyChangePanel request={SAMPLE_REQUEST} host={{ ...host, callTool }} />);
    await userEvent.click(await screen.findByRole("button", { name: "Show all 8 changes" }));
    return { host, next };
  }
  const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));
  /** Save pressed with no answer. */
  async function lose(sample: SampleCase) {
    const made = await scripted(sample);
    await press(SAVE_ALL);
    expect(await screen.findByRole("alert")).toHaveTextContent(LOST);
    return made;
  }
  /** Then the strategy found changed by someone else, and the changes tried on the newer version. */
  async function loseAndTryOnNewer(sample: SampleCase) {
    const made = await lose(sample);
    await press("Try again");
    await press((await screen.findByRole("button", { name: "Try again on the new version" })).textContent!);
    await screen.findByText(ABOVE);
    await waitFor(() => expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled());
    return made;
  }

  it("says the save is still not known when Try again gets no answer, and again after that", async () => {
    const { host } = await lose("saveLostThenNoAnswer");
    await press("Try again");
    const alert = await screen.findByText(`${NO_ANSWER} Try again to find out.`);
    expect(alert).toHaveAttribute("role", "alert");
    saidOnce();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["Try again", "Discard"]);
    expect(host.reports.at(-1)).toEqual({ status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null });
    await press("Try again");
    await waitFor(() => expect(host.calls).toHaveLength(4));
    expect(await screen.findByText(`${NO_ANSWER} Try again to find out.`)).toBeInTheDocument();
    saidOnce();
    expect(host.calls.at(-1)).toEqual({ tool: TRIAL_TOOL, args: { ...SAMPLE_REQUEST_ARGS, operations: OPS } });
  });

  const SAMPLE_REQUEST_ARGS = { tenantContext: "sample-workspace", irId: "sample-strategy", expectedHash: SAMPLE_HASH };

  it("says so when Try again is refused because the request was not complete", async () => {
    const { host } = await lose("saveLostThenIncomplete");
    await press("Try again");
    expect(await screen.findByText(INCOMPLETE)).toBeInTheDocument();
    saidOnce();
    expect(screen.getAllByRole("button").map((button) => button.textContent)).toEqual(["What SigmaRail said", "Discard"]);
    expect(host.reports.at(-1)).toMatchObject({ status: "save_not_confirmed", tickedOperations: OPS, strategyHash: null });
    await press("Discard");
    expect(screen.getByText(/^These changes were set aside here, but it is not known whether the save you pressed went through\./)).toBeInTheDocument();
    expect(host.reports.at(-1)).toEqual({ status: "save_not_confirmed", tickedOperations: [], proposedOperations: 7, strategyHash: null });
  });

  it.each([
    [
      "shared",
      answers({ ok: false, code: "strategy_shared_read_only", message: "Sample refusal: shared." }),
      "The changes could not be tried, because this strategy is shared and can't be edited. Ask the assistant to save a copy of your own and propose the changes there.",
      FIND_OUT,
    ],
    [
      "in the older format",
      answers({ ok: false, code: "legacy_read_only", message: "Sample refusal: older format." }),
      "The changes could not be tried, because this strategy is in the older format, which can't be edited. It can still be read.",
      FIND_OUT,
    ],
    [
      "not found",
      answers({ ok: false, code: "not_found", message: "Sample refusal: no strategy." }),
      "The changes could not be tried, because SigmaRail found no strategy to apply them to. Ask the assistant which strategy it meant.",
      STILL,
    ],
    [
      "not allowed, in the server's own sentence",
      () => Promise.resolve<ToolAnswer>({ kind: "error", message: SAMPLE_SEE_SENTENCE }),
      "The changes could not be tried.",
      FIND_OUT,
    ],
  ])("says so after the refusal's own sentence when Try again finds the strategy %s", async (_, refusal, sentence, after) => {
    const { next } = await lose("saveNoAnswer");
    next.trial = refusal;
    await press("Try again");
    const alert = await screen.findByRole("alert");
    const said = within(alert).getAllByText(/./).filter((each) => each.tagName === "P").map((each) => each.textContent);
    expect(said).toEqual(
      sentence === "The changes could not be tried." ? [sentence, "What came back:", SAMPLE_SEE_SENTENCE, after] : [sentence, after],
    );
    saidOnce();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("says Try again shows what the changes would do now, once the strategy was changed by someone else", async () => {
    const { host, next } = await lose("saveLostAndChanged");
    await press("Try again");
    await screen.findByRole("button", { name: "Try again on the new version" });
    next.trial = noAnswer;
    await press("Try again on the new version");
    expect(await screen.findByText(`${NO_ANSWER} Try again to see what they would change now.`)).toBeInTheDocument();
    saidOnce();
    expect(text()).not.toContain("Try again to find out.");
    next.trial = answers({ ok: false, code: "hash_required", message: "Sample refusal: hash." });
    await press("Try again");
    expect(await screen.findByText(INCOMPLETE)).toBeInTheDocument();
    saidOnce();
    expect(host.calls.at(-1)!.args).toMatchObject({ expectedHash: SAMPLE_NEWER_HASH, operations: OPS });
  });

  it("says a later save that is refused stored nothing, with the earlier save still not known above the list", async () => {
    const { host, next } = await loseAndTryOnNewer("saveLostThenRefused");
    await press(SAVE_ALL);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("SigmaRail refused this save, so it stored nothing.")).toBeInTheDocument();
    expect(alert).not.toHaveTextContent(STILL);
    expect(screen.getByText(ABOVE)).toBeInTheDocument();
    saidOnce();
    expect(host.reports.at(-1)).toEqual({ status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null });
    // Try again tries the changes and offers Save again; nothing says nothing has been saved.
    await press("Try again");
    await waitFor(() => expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled());
    expect(screen.queryByRole("alert")).toBeNull();
    saidOnce();
  });

  it("keeps an error that came back from a later save on screen after the trial finds that save stored nothing", async () => {
    const { host } = await loseAndTryOnNewer("saveLostThenError");
    await press(SAVE_ALL);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getAllByText(/./).map((each) => each.textContent)).toEqual([LOST_WITH_ERROR, "What came back:", SAMPLE_PERMISSION_SENTENCE]);
    expect(screen.queryByText("What SigmaRail said")).toBeNull();
    expect(screen.queryByRole("button", { name: SAVE_ALL })).toBeNull();
    expect(host.reports.at(-1)).toMatchObject({ status: "save_not_confirmed", strategyHash: null });
    // The trial answers on the same version: this save stored nothing, the first is still not known.
    await press("Try again");
    const found = await screen.findByText("Your last save stored nothing. You can save the changes now.");
    expect(within(found.parentElement!).getAllByText(/./).map((each) => each.textContent)).toEqual([
      "Your last save stored nothing. You can save the changes now.",
      "What came back:",
      SAMPLE_PERMISSION_SENTENCE,
    ]);
    expect(screen.getByText(ABOVE)).toBeInTheDocument();
    saidOnce();
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });

  it("keeps the first save not known when a second gets no answer and Try again shows only the second stored nothing", async () => {
    const { host } = await loseAndTryOnNewer("saveLostTwice");
    await press(SAVE_ALL);
    expect(await screen.findByRole("alert")).toHaveTextContent(LOST);
    expect(screen.getByText(ABOVE)).toBeInTheDocument();
    // Two saves are not known here, and each is said once: this one in the message, the earlier one above the list.
    expect(times(STILL)).toBe(1);
    expect(facts()).toBe(2);
    for (const words of NOTHING_SAVED) expect(text()).not.toContain(words);
    expect(host.reports.at(-1)).toEqual({ status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null });
    await press("Try again");
    const stored = await screen.findByText("Your last save stored nothing. You can save the changes now.");
    expect(stored).toHaveFocus();
    expect(screen.getByText(ABOVE)).toBeInTheDocument();
    saidOnce();
    expect(host.reports.at(-1)).toEqual({ status: "save_not_confirmed", tickedOperations: OPS, proposedOperations: 7, strategyHash: null });
    expect(host.calls.at(-1)).toEqual({ tool: TRIAL_TOOL, args: { ...SAMPLE_REQUEST_ARGS, expectedHash: SAMPLE_NEWER_HASH, operations: OPS } });
    // Saving now settles both.
    await press(SAVE_ALL);
    expect(await screen.findByRole("region", { name: "Proposed changes to Momentum 20, Saved" })).toBeInTheDocument();
    expect(text()).not.toContain("not known");
    expect(host.reports.at(-1)).toMatchObject({ status: "saved", tickedOperations: OPS });
  });

  it("says so when Try again after a second lost save finds the changes would change nothing", async () => {
    const { next } = await loseAndTryOnNewer("saveLostTwice");
    await press(SAVE_ALL);
    await screen.findByRole("alert");
    next.trial = answers({ ...sampleTrial(OPS, SAMPLE_NEWER_HASH), changes: [] });
    await press("Try again");
    expect(await screen.findByText("The proposed changes leave the strategy as it is, so there is nothing to save.")).toBeInTheDocument();
    saidOnce();
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("leaves the sentence about the current version out when a later save finds the strategy changed again", async () => {
    const { next } = await loseAndTryOnNewer("saveLostThenRefused");
    next.save = answers({ ok: false, code: "conflict", message: "Sample: changed again.", currentHash: "sample-hash-3" });
    await press(SAVE_ALL);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(OWN_WORDS[2]!, { exact: false })).toBeInTheDocument();
    expect(screen.queryByText(ABOVE)).toBeNull();
    expect(text()).not.toContain("This is what the changes would do to the current version");
    expect(facts()).toBe(1);
    expect(screen.getByRole("region", { name: NOT_CONFIRMED })).toBeInTheDocument();
  });

  it("leaves it out too when Try again after a second lost save finds the strategy changed again", async () => {
    const { next } = await loseAndTryOnNewer("saveLostTwice");
    await press(SAVE_ALL);
    await screen.findByRole("alert");
    next.trial = answers({ ok: false, code: "conflict", message: "Sample: changed again.", currentHash: "sample-hash-3" });
    await press("Try again");
    expect(await screen.findByRole("button", { name: "Try again on the new version" })).toBeInTheDocument();
    expect(text()).not.toContain("This is what the changes would do to the current version");
    expect(facts()).toBe(1);
  });

  it("says only that the earlier save is not known above a list refused without naming a change", async () => {
    const { next } = await loseAndTryOnNewer("saveLostThenRefused");
    next.trial = answers({ ok: false, code: "invalid_edit", message: "Sample refusal: no operation named." });
    await userEvent.click(box(REMOVED));
    expect(await screen.findByText("Not checked, because SigmaRail refused the ticked changes.")).toBeInTheDocument();
    expect(screen.getByText(STILL)).toHaveAttribute("role", "status");
    expect(text()).not.toContain("This is what the changes would do to the current version");
    saidOnce();
  });

  it("does not say Try again finds out when a trial gets no answer after a second lost save", async () => {
    const { next } = await loseAndTryOnNewer("saveLostTwice");
    await press(SAVE_ALL);
    await screen.findByRole("alert");
    next.trial = noAnswer;
    await press("Try again");
    expect(await screen.findByText(`${NO_ANSWER} Try again to see what they would change now.`)).toBeInTheDocument();
    expect(text()).not.toContain("Try again to find out.");
    saidOnce();
  });

  describe("with no save unknown, after the changes were tried on a newer version", () => {
    const CHANGED = "The strategy has changed since these changes were first shown.";
    const FULL = `${CHANGED} This is what they do to the current version.`;
    /** A save found the strategy changed, and the changes were tried on the newer version. */
    async function onNewerVersion() {
      const made = await scripted("saveConflict");
      await press(SAVE_ALL);
      await press((await screen.findByRole("button", { name: "Try again on the new version" })).textContent!);
      expect(await screen.findByText(FULL)).toHaveAttribute("role", "status");
      return made;
    }

    it("keeps the whole sentence while the changes can be made, through a tick and back", async () => {
      await onNewerVersion();
      await userEvent.click(box(REMOVED));
      await screen.findByText("7 of 8 changes ticked");
      expect(screen.getByText(FULL)).toBeInTheDocument();
      await userEvent.click(box(REMOVED));
      await screen.findByText("8 of 8 changes ticked");
      expect(screen.getByText(FULL)).toBeInTheDocument();
    });

    it("shows nothing above the list when a save finds the strategy changed a second time", async () => {
      const { next } = await onNewerVersion();
      next.save = answers({ ok: false, code: "conflict", message: "Sample: changed again.", currentHash: "sample-hash-3" });
      await press(SAVE_ALL);
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Nothing was saved, because this strategy was changed after these changes were tried. Try them again on the new version.",
      );
      expect(text()).not.toContain(CHANGED);
      expect(text()).not.toContain("This is what they do to the current version");
    });

    it.each([
      ["beside a change", { ok: false, code: "invalid_edit", message: "Sample refusal: no.", index: 2 }, true],
      ["naming no change", { ok: false, code: "invalid_edit", message: "Sample refusal: no operation named." }, false],
    ])("says only that the strategy changed when the changes are refused, %s", async (_name, refusal, besideAChange) => {
      const { next } = await onNewerVersion();
      next.trial = answers(refusal);
      await userEvent.click(box(REMOVED));
      const alert = await screen.findByRole("alert");
      expect(alert.closest("li") !== null).toBe(besideAChange);
      if (!besideAChange) expect(alert).toHaveTextContent("Not checked, because SigmaRail refused the ticked changes.");
      expect(screen.getByText(CHANGED)).toHaveAttribute("role", "status");
      expect(text().split(CHANGED)).toHaveLength(2);
      expect(text()).not.toContain("This is what they do to the current version");
    });
  });

  it("shows a refusal that names no change in the sample for it", async () => {
    const host = await showAll("refusalNamesNoChange");
    await userEvent.click(box(REMOVED));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Not checked, because SigmaRail refused the ticked changes.");
    expect(screen.getAllByRole("checkbox")).toHaveLength(7);
    expect(screen.getByRole("button", { name: /^Save 7 changes/ })).toBeDisabled();
    // Ticking it again tries the whole proposal, which the sample answers.
    await userEvent.click(box(REMOVED));
    await waitFor(() => expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled());
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL, TRIAL_TOOL]);
  });

  it("never says nothing was saved, and says once that the save is not known, on 60 paths of presses and answers", async () => {
    // A fixed sequence of pseudo-random numbers, so a failure can be run again.
    let seed = 1502;
    const pick = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return Math.floor((seed / 2147483648) * n);
    };
    const flush = async () => {
      for (let turn = 0; turn < 4; turn += 1) await act(async () => { await Promise.resolve(); });
    };
    const seen = { notConfirmed: 0, once: 0, ownWords: 0, two: 0, changedAgain: 0, listRefused: 0 };
    for (let path = 0; path < 60; path += 1) {
      let current = SAMPLE_HASH;
      let landed: string | null = null;
      const answer = (value: unknown) => Promise.resolve<ToolAnswer>({ kind: "answer", value });
      const callTool: PanelHost["callTool"] = (tool, args) => {
        const sent = args.operations as typeof OPS;
        const hash = args.expectedHash as string;
        const roll = pick(10);
        if (tool === TRIAL_TOOL) {
          // The first trial always answers, so every path has a list to press.
          if (landed === null || roll < 4) return hash === current ? answer(sampleTrial(sent, hash)) : answer({ ok: false, code: "conflict", message: "changed", currentHash: current });
          if (roll === 4) return noAnswer();
          if (roll === 5) return answer({ ok: false, code: "hash_required", message: "Sample refusal: hash." });
          if (roll === 6) return answer({ ok: false, code: "invalid_edit", message: "Sample refusal: no." });
          if (roll === 7) return answer({ ok: false, code: "invalid_edit", message: "Sample refusal: no.", index: 2 });
          if (roll === 8) return Promise.resolve<ToolAnswer>({ kind: "error", message: SAMPLE_SEE_SENTENCE });
          current = `${current}x`;
          return answer({ ok: false, code: "conflict", message: "changed", currentHash: current });
        }
        // Saves mostly get no answer; some of those are stored, and some are followed by a change by someone else.
        if (roll < 6) {
          landed = "unknown";
          if (roll < 2) current = `${current}x`;
          if (roll === 2) current = (sampleTrial(sent, hash) as { after_hash: string }).after_hash;
          return noAnswer();
        }
        if (roll === 6) return answer({ ok: false, code: "strategy_shared_read_only", message: "Sample refusal: shared." });
        if (roll === 7) return Promise.resolve<ToolAnswer>({ kind: "error", message: SAMPLE_PERMISSION_SENTENCE });
        if (hash !== current) return answer({ ok: false, code: "conflict", message: "changed", currentHash: current });
        current = (sampleTrial(sent, hash) as { after_hash: string }).after_hash;
        return answer({ ok: true, irContentHash: current });
      };
      const { unmount } = render(<StrategyChangePanel request={SAMPLE_REQUEST} host={{ callTool, tellAssistant: () => undefined }} />);
      await flush();
      for (let at = 0; at < 14; at += 1) {
        const buttons = screen.queryAllByRole("button").filter((each) => !(each as HTMLButtonElement).disabled && /^(Save|Try again)/.test(each.textContent ?? ""));
        const boxes = screen.queryAllByRole("checkbox").filter((each) => !(each as HTMLInputElement).disabled);
        const discard = screen.queryByRole("button", { name: "Discard" });
        // Save and Try again are pressed most; a checkbox sometimes; Discard seldom.
        const roll = pick(20);
        const target = roll === 0 && discard ? discard : roll < 5 && boxes.length ? boxes[pick(boxes.length)]! : buttons.length ? buttons[pick(buttons.length)]! : boxes.length ? boxes[pick(boxes.length)]! : null;
        if (!target) break;
        fireEvent.click(target);
        await flush();
        const label = screen.getByTestId("strategy-change-panel").getAttribute("aria-label")!;
        if (!label.endsWith("Save not confirmed")) continue;
        seen.notConfirmed += 1;
        const where = `path ${path}, press ${at}: ${text()}`;
        for (const words of NOTHING_SAVED) expect(where).not.toContain(words);
        const own = OWN_WORDS.some((words) => text().includes(words));
        if (own) seen.ownWords += 1;
        else seen.once += 1;
        // The fact is said once in whatever wording. The one state that says two: a save that just
        // got no answer, with an earlier save still not known above the list.
        const two = (text().includes(LOST) || text().includes(LOST_WITH_ERROR)) && text().includes(STILL);
        if (two) seen.two += 1;
        if (text().includes("Try again on the new version")) seen.changedAgain += 1;
        if (text().includes("SigmaRail refused the ticked changes")) seen.listRefused += 1;
        expect([where, facts()]).toEqual([where, two ? 2 : 1]);
        if (text().includes("Try again on the new version") || text().includes("SigmaRail refused the ticked changes")) {
          expect(where).not.toContain("This is what the changes would do to the current version");
        }
      }
      unmount();
    }
    // The paths did reach what they check.
    expect(seen.notConfirmed).toBeGreaterThan(150);
    expect(seen.once).toBeGreaterThan(40);
    expect(seen.ownWords).toBeGreaterThan(40);
    expect(seen.two).toBeGreaterThan(5);
    expect(seen.changedAgain).toBeGreaterThan(5);
    expect(seen.listRefused).toBeGreaterThan(5);
  }, 60000);
});
