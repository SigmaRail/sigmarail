import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrategyChangePanel } from "./StrategyChangePanel";
import { EDIT_TOOL, TRIAL_TOOL } from "./panelHost";
import {
  SAMPLE_DEPENDENCY_MESSAGE,
  SAMPLE_HASH,
  SAMPLE_NAME,
  SAMPLE_OPERATIONS as OPS,
  SAMPLE_PERMISSION_SENTENCE,
  SAMPLE_REQUEST,
  SAMPLE_SEE_SENTENCE,
  SAMPLE_VALUE_MESSAGE,
  sampleHost,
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
const SAVE_ALL = 'Save 8 changes to "Momentum 20"';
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
    // Seven checkboxes for eight changes: one operation makes two of them.
    expect(screen.getAllByRole("checkbox")).toHaveLength(7);
    const both = box("Include: Settings, Added: The 50-session average of the close. Include: Risk, Added:");
    const item = both.closest("li")!;
    expect(within(item).getByText("No description is available for this change.")).toBeInTheDocument();
    // A long value waits behind a link.
    expect(within(item).queryByText(/"id":\s*"trend-stop"/)).toBeNull();
    await userEvent.click(within(item).getByRole("button", { name: "Show value" }));
    expect(within(item).getByText(/"id":\s*"trend-stop"/)).toBeInTheDocument();
    expect(screen.getByText("Changed: Rule order")).toBeInTheDocument();
    expect(screen.getByText("Limit order, then market order.")).toBeInTheDocument();
  });

  it("reads a percent of equity as a percent in Was and in the field, with its words beside it", async () => {
    await showAll();
    const field = await screen.findByRole("textbox", { name: "Largest position, new value, percent of equity" });
    expect(field).toHaveValue("8");
    const line = field.closest("li")!;
    expect(within(line).getByText("10% of equity")).toBeInTheDocument();
    expect(within(line).getByText("% of equity")).toBeInTheDocument();
    expect(within(line).queryByText(/fraction of equity/)).toBeNull();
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
    expect(screen.getByRole("button", { name: 'Save 7 changes to "Momentum 20"' })).toBeEnabled();
    expect(tools(host)).toEqual([TRIAL_TOOL, TRIAL_TOOL]);
    expect(host.calls[1]!.args.operations).toEqual([OPS[0], OPS[1], OPS[2], OPS[4], OPS[5], OPS[6]]);
  });

  it("shows the server's refusal beside the change that needs the unticked one, and takes Save away", async () => {
    show();
    await userEvent.click(await screen.findByRole("checkbox", { name: FIRST_ALPHA }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This change can't be made without one you unticked. Tick that change again, or untick this one.");
    expect(alert.closest("li")).toHaveTextContent("Added: Buy more when the close is a 20-session high.");
    expect(within(alert).getByText("What SigmaRail said")).toBeInTheDocument();
    expect(within(alert).getByText(SAMPLE_DEPENDENCY_MESSAGE)).not.toBeVisible();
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
    await userEvent.click(await screen.findByRole("button", { name: 'Save 7 changes to "Momentum 20"' }));
    expect(await screen.findByText('7 changes were saved to "Momentum 20".')).toBeInTheDocument();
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
      savedHash: `${SAMPLE_HASH}+0.1.2.4.5.6`,
    });
  });

  it("sends nothing on Discard", async () => {
    const host = show();
    await userEvent.click(await screen.findByRole("button", { name: "Discard" }));
    expect(screen.getByText("Nothing was saved. To see these changes again, ask the assistant to propose them.")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(tools(host)).toEqual([TRIAL_TOOL]);
    expect(host.reports.at(-1)).toEqual({ status: "discarded", tickedOperations: [], proposedOperations: 7, savedHash: null });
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

  it("shows a permission refusal as the server's sentence in full and keeps Save", async () => {
    show("saveNotAllowed");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(`Nothing was saved.${SAMPLE_PERMISSION_SENTENCE}`);
    expect(within(alert).queryByText("What SigmaRail said")).toBeNull();
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });

  it("after a save that got no answer, finds out by a trial: the changes were not saved", async () => {
    const host = show("saveNoAnswer");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The save did not finish, because SigmaRail did not answer. It is not known whether the changes were saved. Try again to find out.",
    );
    expect(screen.queryByRole("button", { name: SAVE_ALL })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The changes were not saved. You can save them now.")).toBeInTheDocument();
    expect(tools(host)).toEqual([TRIAL_TOOL, EDIT_TOOL, TRIAL_TOOL]);
    expect(host.calls[2]!.args.expectedHash).toBe(SAMPLE_HASH);
    expect(screen.getByRole("button", { name: SAVE_ALL })).toBeEnabled();
  });

  it("after a save that got no answer, says the strategy holds the changes, without the word Saved", async () => {
    const host = show("saveLandedUnseen");
    await userEvent.click(await screen.findByRole("button", { name: SAVE_ALL }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The strategy now holds these changes. There is nothing to save.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Proposed changes to Momentum 20" })).toBeInTheDocument();
    expect(screen.queryByText("Saved")).toBeNull();
    expect(screen.queryByText("Not saved")).toBeNull();
    expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
    expect(host.reports.at(-1)!.status).toBe("holds_changes");
  });
});

describe("a trial that fails", () => {
  it("is shown in place of the list, never as no change", async () => {
    show("trialNoAnswer");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The changes could not be tried, because SigmaRail did not answer. Nothing was saved.",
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
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Discard"]);
  });

  it("shows a permission refusal as the server's sentence in full, with Try again", async () => {
    show("trialNotAllowed");
    expect(await screen.findByRole("alert")).toHaveTextContent(`The changes could not be tried.${SAMPLE_SEE_SENTENCE}`);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Try again", "Discard"]);
  });
});
