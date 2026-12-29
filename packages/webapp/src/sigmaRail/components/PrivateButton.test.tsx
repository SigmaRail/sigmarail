import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { setPrivate } from "../lib/privacy";
import { HistoryNavigation } from "./HistoryNavigation";
import { PrivateButton } from "./PrivateButton";

jest.mock("./RuntimeStatus", () => ({ RuntimeStatus: () => <span>Build</span> }));
jest.mock("../learn/LearnButton", () => ({ LearnButton: () => <button type="button">Learn</button> }));

afterEach(() => setPrivate(false));

describe("Private in the top bar (issue 1654)", () => {
  it("its name is its label, the hint says what it does, and the choice is kept in this browser", () => {
    render(<PrivateButton />);
    const button = screen.getByRole("button", { name: "Private: off" });
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(button).toHaveAccessibleDescription("Hide your cash amounts and share counts. Percentages and stock prices stay.");
    fireEvent.click(button);
    const on = screen.getByRole("button", { name: "Private: on" });
    expect(on).toHaveAttribute("aria-pressed", "true");
    expect(on).toHaveAccessibleDescription(
      "Your cash amounts and share counts are hidden on Dashboard and Deploy. Percentages and stock prices stay.",
    );
    expect(window.localStorage.getItem("sigmarail.dashboard.private")).toBe("1");
  });

  it("sits in the bar every Studio page has, between Build and Learn", () => {
    render(
      <MemoryRouter>
        <HistoryNavigation current="Market" />
      </MemoryRouter>,
    );
    const bar = screen.getByRole("banner", { name: "Page history" });
    expect(bar.textContent).toBe("MarketBuildPrivate: offHide your cash amounts and share counts. Percentages and stock prices stay.Learn");
    // The selected tab's name is the page's one first heading: read out everywhere, seen on a phone only.
    const heading = screen.getByRole("heading", { level: 1, name: "Market" });
    expect(heading.className).toContain("sm:sr-only");
  });

  it("names the tab without a second first heading on a page that has its own", () => {
    render(
      <MemoryRouter>
        <HistoryNavigation current="Charts" heading={false} />
      </MemoryRouter>,
    );
    expect(screen.queryByRole("heading")).toBeNull();
    expect(screen.getByTestId("current-tab").textContent).toBe("Charts");
  });
});
