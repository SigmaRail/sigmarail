/** The two dialogs of "How do you want to begin?": naming a copy (#671) and choosing a screen (#431). */
import { useState } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ChooseScreenDialog, type ScreenChoices } from "./ChooseScreenDialog";
import { NameCopyDialog } from "./NameCopyDialog";
import type { V3Query } from "./v3Document";

const query = (limit: number): V3Query => ({ type: "query", version: 1, from: "stocks", fields: {}, order_by: [], limit: { type: "lit", value: limit } }) as unknown as V3Query;
const SCREENS = [
  { id: "7", name: "Leaders near highs", query: query(25) },
  { id: "9", name: "Quiet pullbacks", query: query(40) },
];

function Naming({ onCreate = jest.fn() }: { onCreate?: (name: string) => void }) {
  const [name, setName] = useState<string | null>(null);
  return (
    <>
      <button type="button" onClick={() => setName("Liquid relative-strength leaders")}>
        Copy and edit
      </button>
      <NameCopyDialog exampleName={name} onCreate={onCreate} onCancel={() => setName(null)} />
    </>
  );
}

function Choosing({ choices, onUse = jest.fn(), onOpenScreener = jest.fn() }: { choices: ScreenChoices; onUse?: jest.Mock; onOpenScreener?: jest.Mock }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>
        Choose a screen
      </button>
      <ChooseScreenDialog open={open} choices={choices} onUse={onUse} onOpenScreener={onOpenScreener} onCancel={() => setOpen(false)} />
    </>
  );
}

describe("Name your copy (#671)", () => {
  it("starts as Copy of the example's name, and Create copy gives the name typed", async () => {
    const onCreate = jest.fn();
    render(<Naming onCreate={onCreate} />);
    await userEvent.click(screen.getByRole("button", { name: "Copy and edit" }));
    const dialog = screen.getByRole("dialog", { name: "Name your copy" });
    const field = within(dialog).getByRole("textbox", { name: "Strategy name" }) as HTMLInputElement;
    expect(field.value).toBe("Copy of Liquid relative-strength leaders");
    expect(field).toHaveFocus();
    await userEvent.clear(field);
    await userEvent.type(field, "  My leaders  {Enter}");
    expect(onCreate.mock.calls).toEqual([["My leaders"]]);
  });

  it("refuses an empty name in words, and creates nothing", async () => {
    const onCreate = jest.fn();
    render(<Naming onCreate={onCreate} />);
    await userEvent.click(screen.getByRole("button", { name: "Copy and edit" }));
    const field = screen.getByRole("textbox", { name: "Strategy name" });
    await userEvent.clear(field);
    expect(screen.queryByRole("alert")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Create copy" }));
    expect(screen.getByRole("alert").textContent).toBe("Enter a name for the copy.");
    expect(field).toHaveAccessibleDescription("Enter a name for the copy.");
    expect(onCreate).not.toHaveBeenCalled();
    await userEvent.type(field, "A");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each(["{Escape}", "Cancel"])("%s closes it, creates nothing, and focus is back on the button that opened it", async (how) => {
    const onCreate = jest.fn();
    render(<Naming onCreate={onCreate} />);
    const opener = screen.getByRole("button", { name: "Copy and edit" });
    await userEvent.click(opener);
    if (how === "Cancel") await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    else await userEvent.keyboard(how);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onCreate).not.toHaveBeenCalled();
    await waitFor(() => expect(opener).toHaveFocus());
  });
});

describe("Choose a screen (#431)", () => {
  it("lists the saved screens, and Use this screen gives the one chosen, by keyboard alone", async () => {
    const onUse = jest.fn();
    render(<Choosing choices={{ state: "ready", screens: SCREENS }} onUse={onUse} />);
    screen.getByRole("button", { name: "Choose a screen" }).focus();
    await userEvent.keyboard("{Enter}");
    const dialog = screen.getByRole("dialog", { name: "Choose a screen" });
    expect(within(dialog).getAllByRole("radio").map((radio) => (radio as HTMLInputElement).labels![0]!.textContent)).toEqual([
      "Leaders near highs",
      "Quiet pullbacks",
    ]);
    expect(within(dialog).getByRole("button", { name: "Use this screen" })).toBeDisabled();
    within(dialog).getByRole("radio", { name: "Quiet pullbacks" }).focus();
    await userEvent.keyboard(" ");
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this screen" }));
    expect(onUse.mock.calls).toEqual([[SCREENS[1]]]);
  });

  it("with no saved screens says so and opens the Screener, with no list and nothing to use", async () => {
    const onOpenScreener = jest.fn();
    render(<Choosing choices={{ state: "ready", screens: [] }} onOpenScreener={onOpenScreener} />);
    await userEvent.click(screen.getByRole("button", { name: "Choose a screen" }));
    const dialog = screen.getByRole("dialog", { name: "Choose a screen" });
    expect(dialog.textContent).toContain("You have no saved screens yet. Save one in the Screener, then start from it here.");
    expect(within(dialog).queryByRole("radiogroup")).toBeNull();
    expect(within(dialog).queryByRole("button", { name: "Use this screen" })).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Open the Screener" }));
    expect(onOpenScreener).toHaveBeenCalledTimes(1);
  });

  it("a list that didn't load says so, and Try again asks for it again", async () => {
    const onRetry = jest.fn();
    render(<Choosing choices={{ state: "failed", onRetry }} />);
    await userEvent.click(screen.getByRole("button", { name: "Choose a screen" }));
    const dialog = screen.getByRole("dialog", { name: "Choose a screen" });
    expect(within(dialog).getByRole("alert").textContent).toBe("Your screens couldn't be loaded.");
    expect(within(dialog).queryByRole("radiogroup")).toBeNull();
    await userEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("Escape cancels: nothing is used, and focus is back on the button that opened it", async () => {
    const onUse = jest.fn();
    render(<Choosing choices={{ state: "ready", screens: SCREENS }} onUse={onUse} />);
    const opener = screen.getByRole("button", { name: "Choose a screen" });
    await userEvent.click(opener);
    await userEvent.click(screen.getByRole("radio", { name: "Leaders near highs" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(onUse).not.toHaveBeenCalled();
    await waitFor(() => expect(opener).toHaveFocus());
  });
});
