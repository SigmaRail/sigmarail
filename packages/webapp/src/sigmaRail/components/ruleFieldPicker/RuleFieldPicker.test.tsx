import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { RuleFieldPickerExample } from "../stories/RuleFieldPickerExample";
import {
  ADD,
  CLOSE,
  CLOSE_TAKEN,
  FULL,
  LOOK_BACK_PROBLEM,
  NO_SCREEN,
  READY,
  ROE,
  RS_RATING,
  SMA50,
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
  const { unmount } = render(
    <RuleFieldPicker label="First value" catalog={READY} fit="number" chosen={null} {...calls} {...props} />
  );
  return { ...calls, unmount, user: userEvent.setup() };
}

const setWidth = (width: number) => {
  Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
};
beforeEach(() => setWidth(1440));
/** Closing gives the focus back a moment later. */
const settle = () => act(() => new Promise((resolve) => setTimeout(resolve, 20)));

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
    // The person is on the way to Universe, so the field doesn't pull the focus back.
    await settle();
    expect(closedField()).not.toHaveFocus();
  });

  it("marks only the field the rule reads as chosen, wherever the highlight is", async () => {
    const { user } = setup({ chosen: CLOSE, defaultOpen: true });
    await user.type(searchBox(), "{Home}");
    expect(highlighted()).not.toBe("Closing price (price)");
    const marked = screen.getAllByRole("option").filter((option) => option.getAttribute("aria-selected") === "true");
    expect(marked.map((option) => option.textContent)).toEqual(["Closing price (price)✓"]);
  });

  it("shows what the highlighted field means at the foot, and reads it with the field", async () => {
    const { user } = setup({ catalog: FULL, chosen: RS_RATING, defaultOpen: true });
    const meaning = "How the stock's price performance ranks against all others. 99 is the strongest.";
    expect(screen.getByText(meaning)).toBeVisible();
    expect(screen.getByRole("option", { selected: true })).toHaveAccessibleDescription(meaning);
    await user.type(searchBox(), "{End}");
    expect(screen.queryByText(meaning)).toBeNull();
    await user.type(searchBox(), "return on equity");
    expect(screen.queryByText(meaning)).toBeNull();
    expect(screen.getByRole("option")).toHaveAccessibleDescription(
      "Your Universe already returns 200 fields, the most it can. Remove one to add another. Net income divided by shareholders' equity."
    );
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

  it("picks the exact name with Enter, though a longer name comes first in the Universe", async () => {
    const slope = ADD.filter(({ name }) => name === "sma50d_slope_20d");
    const { user, onPick } = setup({
      catalog: { ...READY, universe: slope, add: ADD.filter((field) => !slope.includes(field)) },
      defaultOpen: true,
    });
    await user.type(searchBox(), " SMA50d ");
    expect(optionTitles()[0]).toBe("50-day moving average change over 20 sessions (fraction)");
    expect(highlighted()).toBe(SMA50_TITLE);
    await user.keyboard("{Enter}");
    expect(onPick.mock.calls).toEqual([[SMA50, { adds: true }]]);
  });

  it("passes over an exact name that can't be picked", () => {
    const add = [{ ...CLOSE, nameTaken: true }, SMA50];
    setup({ catalog: { ...READY, universe: [RS_RATING], add }, initialSearch: "close", defaultOpen: true });
    expect(optionTitles()).toEqual(["VIX close", "Closing price (price)"]);
    expect(highlighted()).toBe("VIX close");
  });

  it("says when nothing matches", async () => {
    const { user } = setup({ defaultOpen: true });
    await user.type(searchBox(), "zebra");
    expect(screen.getByText('No field matches “zebra”.')).toBeVisible();
    expect(screen.queryAllByRole("option")).toEqual([]);
  });

  it("says which kind of value fits, unless the search has nothing to do with a field left out", async () => {
    const { user } = setup({ defaultOpen: true });
    const kind = "Only fields that hold a number fit here.";
    expect(screen.getByText(kind)).toBeVisible();
    expect(screen.queryByRole("option", { name: /^Sector/ })).toBeNull();
    await user.type(searchBox(), "zebra");
    expect(screen.queryByText(kind)).toBeNull();
    await user.clear(searchBox());
    await user.type(searchBox(), "sector");
    expect(screen.getByText('No field matches “sector”.')).toBeVisible();
    expect(screen.getByText(kind)).toBeVisible();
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

  it("leaves with Shift+Tab from the search box, back to the field", async () => {
    const { user } = setup();
    await user.click(closedField());
    await user.tab({ shift: true });
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(closedField()).toHaveFocus();
  });

  it("reaches a meaning too long for the foot with Tab, so the arrows scroll it", async () => {
    const { user } = setup({ firstTime: true, chosen: RS_RATING });
    await user.click(closedField());
    const foot = screen.getByText(/^How the stock's price performance ranks/);
    Object.defineProperty(foot, "clientHeight", { value: 168 });
    Object.defineProperty(foot, "scrollHeight", { value: 200 });
    await user.tab();
    expect(foot).toHaveFocus();
    await user.tab({ shift: true });
    expect(searchBox()).toHaveFocus();
    await user.tab();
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

describe("what adding a field does", () => {
  const SAME_STOCKS = /Adding it doesn't change which stocks the screen returns\./;

  it("promises the same stocks, unless the screen looks back over past sessions", () => {
    const open = { firstTime: true, defaultOpen: true };
    const { unmount } = setup(open);
    expect(screen.getByText(HINT)).toHaveTextContent(SAME_STOCKS);
    unmount();
    setup({ ...open, catalog: { ...READY, looksBack: true } });
    expect(screen.getByText(HINT)).not.toHaveTextContent(SAME_STOCKS);
  });
});

describe("a phone", () => {
  it("picks from the sheet, back to the field", async () => {
    setWidth(390);
    const { user, onPick } = setup();
    await user.click(closedField());
    await user.click(screen.getByRole("option", { name: SMA50_TITLE }));
    expect(onPick.mock.calls).toEqual([[SMA50, { adds: true }]]);
    expect(screen.queryByRole("dialog")).toBeNull();
    await settle();
    expect(closedField()).toHaveFocus();
  });

  it("goes to Universe from the sheet, the focus not pulled back", async () => {
    setWidth(390);
    const { user, onGoToUniverse } = setup({ catalog: NO_SCREEN });
    await user.click(closedField());
    await user.click(screen.getByRole("button", { name: "Go to Universe" }));
    expect(onGoToUniverse).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    await settle();
    expect(closedField()).not.toHaveFocus();
  });

  it("keeps the search when the window crosses into a phone's width and back", async () => {
    const { user } = setup();
    await user.click(closedField());
    await user.keyboard("equity");
    for (const [width, sheet] of [
      [600, true],
      [1024, false],
    ] as const) {
      setWidth(width);
      fireEvent(window, new Event("resize"));
      await settle();
      expect(screen.getByRole("dialog", { name: "Find a field" }).classList.contains("bottom-0")).toBe(sheet);
      expect(searchBox()).toHaveValue("equity");
      expect(searchBox()).toHaveFocus();
    }
    await user.keyboard("{Escape}");
    await user.click(closedField());
    expect(searchBox()).toHaveValue("");
  });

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
