import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { RuleFieldPickerExample } from "../stories/RuleFieldPickerExample";
import {
  CLOSE_TAKEN,
  FULL,
  LOOK_BACK_PROBLEM,
  NO_SCREEN,
  READY,
  ROE,
  RS_RATING,
} from "../stories/ruleFieldPickerFixtures";
import { RuleFieldPicker, type RuleFieldPickerProps } from "./RuleFieldPicker";

const SMA50_TITLE = "50-day simple moving average (price)";
const HINT = /^Picking one of these also adds it/;

const closedField = () => screen.getByRole("button", { name: /^First value:/ });
const searchBox = () => screen.getByRole("combobox", { name: "Find a field" });
const optionTitles = () =>
  screen.getAllByRole("option").map((option) => option.querySelector("span span")?.textContent);
/** The title the search box points a screen reader at. */
const highlighted = () =>
  document.getElementById(searchBox().getAttribute("aria-activedescendant") ?? "")?.querySelector("span span")
    ?.textContent;
const announced = () =>
  screen
    .getAllByRole("status")
    .map((line) => line.textContent)
    .join("");

function setup(props: Partial<RuleFieldPickerProps> = {}) {
  const calls = { onPick: jest.fn(), onRetry: jest.fn(), onGoToUniverse: jest.fn() };
  render(<RuleFieldPicker label="First value" catalog={READY} fit="number" chosen={null} {...calls} {...props} />);
  return { ...calls, user: userEvent.setup() };
}

const setWidth = (width: number) => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
};
beforeEach(() => setWidth(1440));

describe("picking", () => {
  it("picks a returned field without adding it, and closes", async () => {
    const { user, onPick } = setup();
    await user.click(screen.getByRole("button", { name: "First value: Choose a field…" }));
    await user.click(screen.getByRole("option", { name: RS_RATING.title }));
    expect(onPick.mock.calls).toEqual([[RS_RATING, { adds: false }]]);
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(closedField()).toHaveFocus();
  });

  it("does nothing on a greyed field, by click or Enter, and reads its reason", async () => {
    const { user, onPick } = setup({ catalog: CLOSE_TAKEN, initialSearch: "closing price", defaultOpen: true });
    const option = screen.getByRole("option", { name: /^Closing price/ });
    expect(option).toHaveAttribute("aria-disabled", "true");
    expect(option).toHaveTextContent(
      "Your Universe already uses this name for a different column. Rename that column to add this field."
    );
    await user.click(option);
    searchBox().focus();
    await user.keyboard("{Enter}");
    expect(onPick).not.toHaveBeenCalled();
    expect(searchBox()).toBeVisible();
  });

  it.each([
    ["full", FULL, "Your Universe already returns 200 fields, the most it can. Remove one to add another."],
    ["without a screen", NO_SCREEN, "Pick a screen in Universe first. Fields are added to the screen."],
  ])("greys the whole add group once when Universe is %s", async (_, catalog, reason) => {
    const { user, onGoToUniverse } = setup({ catalog, defaultOpen: true });
    const add = within(screen.getByRole("group", { name: /^Add to Universe/ })).getAllByRole("option");
    // 14 stored fields, less the yes/no one and the text one.
    expect(add).toHaveLength(12);
    for (const option of add) expect(option).toHaveAccessibleDescription(expect.stringContaining(reason));
    expect(screen.getByRole("option", { name: "Return since entry" })).not.toHaveAttribute("aria-disabled");
    expect(screen.getAllByText(reason)).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Go to Universe" }));
    expect(onGoToUniverse).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});

describe("searching", () => {
  it("narrows the list, highlights the first match and counts what is left of the add group", async () => {
    const { user } = setup({ defaultOpen: true });
    await user.type(searchBox(), "50 day average");
    expect(optionTitles()).toEqual([
      "50-day exponential moving average (price)",
      "50-day moving average change over 20 sessions (fraction)",
      SMA50_TITLE,
      "Close distance from the 50-day moving average (fraction)",
      "Close distance from the 50-day moving average (fraction)",
      "Relative strength rating, 50-day average (percentile 0-100)",
      // Found inside a word ("150"), so last.
      "150-day simple moving average (price)",
    ]);
    expect(screen.getByRole("group")).toHaveAccessibleName("Add to Universe 7 of 12");
    expect(highlighted()).toBe("50-day exponential moving average (price)");
  });

  it("highlights the first field that can be picked, past greyed ones", () => {
    const add = [
      { id: "row.a", name: "a", title: "Range A", nameTaken: true },
      { id: "row.b", name: "b", title: "Range B" },
    ];
    setup({ catalog: { ...READY, add }, initialSearch: "range", defaultOpen: true });
    expect(highlighted()).toBe("Range B");
  });

  it("says when nothing matches", async () => {
    const { user } = setup({ defaultOpen: true });
    await user.type(searchBox(), "zebra");
    expect(screen.getByText('No field matches "zebra".')).toBeVisible();
    expect(screen.queryAllByRole("option")).toEqual([]);
  });

  it("says which kind of value fits", () => {
    setup({ defaultOpen: true });
    expect(screen.getByText("Only fields that hold a number fit here.")).toBeVisible();
    expect(screen.queryByRole("option", { name: /^Sector/ })).toBeNull();
  });
});

describe("loading", () => {
  it("says it is loading", () => {
    setup({ catalog: { status: "loading" }, defaultOpen: true });
    expect(screen.getByText("Loading fields…")).toBeVisible();
  });

  it("offers another try when the fields didn't load", async () => {
    const { user, onRetry } = setup({ catalog: { status: "failed" }, defaultOpen: true });
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The fields didn't load. Your strategy is unchanged. Try again"
    );
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    expect(searchBox()).toHaveFocus();
  });
});

describe("the keyboard", () => {
  it.each(["{Enter}", " ", "{ArrowDown}"])("opens with %j, the cursor in the search box", async (key) => {
    const { user } = setup();
    act(() => closedField().focus());
    await user.keyboard(key);
    expect(searchBox()).toHaveFocus();
    expect(searchBox()).toHaveValue("");
  });

  it("moves with the arrows, Home and End, and stops at the ends", async () => {
    const { user } = setup({ chosen: RS_RATING, defaultOpen: true });
    act(() => searchBox().focus());
    expect(highlighted()).toBe("Relative strength rating (percentile 0-100)");
    await user.keyboard("{ArrowUp}{ArrowDown}");
    expect(highlighted()).toBe("Closing price (price)");
    await user.keyboard("{End}{ArrowDown}");
    expect(highlighted()).toBe("Volatility, 20 sessions (percent, annualised)");
    await user.keyboard("{Home}");
    expect(highlighted()).toBe("Relative strength rating (percentile 0-100)");
  });

  it("closes with Escape, changing nothing", async () => {
    const { user, onPick } = setup();
    await user.click(closedField());
    await user.keyboard("{ArrowDown}{Escape}");
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(closedField()).toHaveFocus();
    expect(onPick).not.toHaveBeenCalled();
  });

  it("leaves with Tab when the list has no button", async () => {
    const { user } = setup({ firstTime: true });
    await user.click(closedField());
    await user.tab();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(closedField()).toHaveFocus();
  });

  it("reaches the list's button with Tab first, which brings the hint back", async () => {
    const { user } = setup();
    await user.click(closedField());
    expect(screen.queryByText(HINT)).toBeNull();
    await user.tab();
    expect(screen.getByRole("button", { name: "What adding a field does" })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(screen.getByText(HINT)).toBeVisible();
    expect(searchBox()).toHaveFocus();
  });
});

describe("a phone", () => {
  it("opens as a dialog that Escape closes, back to the field", async () => {
    setWidth(390);
    const { user } = setup();
    await user.click(closedField());
    expect(screen.getByRole("dialog", { name: "Find a field" })).toHaveClass("bottom-0");
    expect(searchBox()).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(closedField()).toHaveFocus();
  });
});

describe("after adding a field", () => {
  it("adds, announces, and undoes by keyboard, the focus back on the field", async () => {
    const user = userEvent.setup();
    render(<RuleFieldPickerExample fit="number" firstTime chosen={RS_RATING} />);
    await user.tab();
    await user.keyboard("{Enter}");
    await user.keyboard("sma50d{Enter}");
    expect(closedField()).toHaveAccessibleName(`First value: ${SMA50_TITLE}`);
    expect(closedField()).toHaveFocus();
    expect(announced()).toBe(`Added ${SMA50_TITLE} to Universe.`);

    await user.tab();
    expect(screen.getByRole("button", { name: `Undo adding ${SMA50_TITLE} to Universe` })).toHaveFocus();
    await user.keyboard("{Enter}");
    expect(closedField()).toHaveAccessibleName(`First value: ${RS_RATING.title}`);
    expect(closedField()).toHaveFocus();
    expect(announced()).toBe(`Removed ${SMA50_TITLE} from Universe. This rule is back as it was.`);
    expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
  });

  it("shows Check's problem with the notice, and Undo clears both", async () => {
    const user = userEvent.setup();
    render(
      <RuleFieldPickerExample defaultOpen initialSearch="return on equity" problemFor={() => LOOK_BACK_PROBLEM} />
    );
    await user.click(screen.getByRole("option", { name: ROE.title }));
    expect(announced()).toBe(`Added ${ROE.title} to Universe.${LOOK_BACK_PROBLEM}`);
    expect(screen.getByRole("button", { name: "Go to Universe" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: `Undo adding ${ROE.title} to Universe` }));
    expect(screen.queryByText(LOOK_BACK_PROBLEM)).toBeNull();
    expect(screen.queryByRole("button", { name: "Go to Universe" })).toBeNull();
  });
});
