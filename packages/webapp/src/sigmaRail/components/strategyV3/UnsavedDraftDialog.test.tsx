import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { UnsavedDraftDialog, type UnsavedDraftQuestion } from "./UnsavedDraftDialog";

const onKeep = jest.fn();
const onDiscard = jest.fn();
const onUseScreen = jest.fn();

/** A page with the button that asks; keeping the draft closes the question, as the flows will. */
function Page({ question }: { question: UnsavedDraftQuestion }) {
  const [asking, setAsking] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setAsking(true)}>
        Ask
      </button>
      {asking ? (
        <UnsavedDraftDialog
          question={question}
          onKeep={() => {
            onKeep();
            setAsking(false);
          }}
          onDiscard={onDiscard}
          onUseScreen={onUseScreen}
        />
      ) : null}
    </>
  );
}

async function ask(question: UnsavedDraftQuestion) {
  render(<Page question={question} />);
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
  return screen.getByRole("alertdialog", { name: "You have an unsaved draft" });
}

const buttons = () => screen.getAllByRole("button").map((button) => button.textContent);

beforeEach(() => jest.clearAllMocks());

describe("the question before an unsaved draft is replaced (#1359)", () => {
  it.each<[string, UnsavedDraftQuestion, string, string[]]>([
    [
      "the worked example",
      { from: "example", draftName: "Breakout 50" },
      '"Breakout 50" isn\'t saved. Opening the worked example discards it, and it can\'t be brought back.',
      ["Keep my draft", "Discard it and open the example"],
    ],
    [
      "a blank strategy",
      { from: "blank", draftName: "Breakout 50" },
      '"Breakout 50" isn\'t saved. Starting a blank strategy discards it, and it can\'t be brought back.',
      ["Keep my draft", "Discard it and start blank"],
    ],
    [
      "Copy and edit",
      { from: "copy", draftName: "Breakout 50" },
      '"Breakout 50" isn\'t saved. Copying this example discards it, and it can\'t be brought back.',
      ["Keep my draft", "Discard it and copy the example"],
    ],
    [
      "a screen",
      { from: "screen", draftName: "Breakout 50", screenName: "New highs" },
      '"Breakout 50" isn\'t saved. You can put the screen "New highs" in its Universe, or discard the draft and start a new one.',
      ["Keep my draft", "Use the screen in this draft", "Discard it and start a new one"],
    ],
  ])("asked from %s, it names the draft and what each choice does", async (_, question, body, labels) => {
    const dialog = await ask(question);
    expect(dialog).toHaveAccessibleDescription(body);
    expect(buttons()).toEqual(labels);
  });

  it.each([null, undefined, "", "  "])("calls a draft named %p Untitled strategy", async (draftName) => {
    const dialog = await ask({ from: "blank", draftName });
    expect(dialog).toHaveAccessibleDescription(
      '"Untitled strategy" isn\'t saved. Starting a blank strategy discards it, and it can\'t be brought back.',
    );
  });

  it("starts on Keep my draft, and Tab goes round the choices without leaving", async () => {
    await ask({ from: "screen", draftName: "Breakout 50", screenName: "New highs" });
    const [keep, use, discard] = screen.getAllByRole("button");
    expect(keep).toHaveFocus();
    await userEvent.tab();
    expect(use).toHaveFocus();
    await userEvent.tab();
    expect(discard).toHaveFocus();
    await userEvent.tab();
    expect(keep).toHaveFocus();
    await userEvent.tab({ shift: true });
    expect(discard).toHaveFocus();
  });

  it.each([
    ["Escape", () => userEvent.keyboard("{Escape}")],
    ["Keep my draft", () => userEvent.click(screen.getByRole("button", { name: "Keep my draft" }))],
  ])("%s keeps the draft once and returns focus to the button that asked", async (_, answer) => {
    await ask({ from: "example", draftName: "Breakout 50" });
    await answer();
    expect(onKeep).toHaveBeenCalledTimes(1);
    expect(onDiscard).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toHaveFocus());
  });

  it("a click beside the question answers nothing", async () => {
    const dialog = await ask({ from: "example", draftName: "Breakout 50" });
    fireEvent.pointerDown(document.body);
    fireEvent.click(document.body);
    expect(dialog).toBeInTheDocument();
    expect(onKeep).not.toHaveBeenCalled();
    expect(onDiscard).not.toHaveBeenCalled();
  });

  it("each other choice reports only itself", async () => {
    await ask({ from: "screen", draftName: "Breakout 50", screenName: "New highs" });
    await userEvent.click(screen.getByRole("button", { name: "Use the screen in this draft" }));
    expect([onKeep, onUseScreen, onDiscard].map((fn) => fn.mock.calls.length)).toEqual([0, 1, 0]);
    await userEvent.click(screen.getByRole("button", { name: "Discard it and start a new one" }));
    expect([onKeep, onUseScreen, onDiscard].map((fn) => fn.mock.calls.length)).toEqual([0, 1, 1]);
  });
});
