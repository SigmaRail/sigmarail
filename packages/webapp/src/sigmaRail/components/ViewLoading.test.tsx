import { readFileSync } from "fs";
import { join } from "path";
import { render, screen } from "@testing-library/react";
import { StudioLoading, ViewLoading } from "./ViewLoading";

/** The app shell while a page's code arrives (#418, #1000): words at once, no grey blocks. */
describe("ViewLoading", () => {
  it("names the page that is opening, and draws no grey blocks", () => {
    const { container } = render(<ViewLoading tab="screens" />);
    expect(screen.getByTestId("view-loading")).toHaveTextContent(/^Loading Screens…$/);
    expect(container.querySelector(".animate-pulse")).toBeNull();
  });

  it("names every page by its rail name", () => {
    const names = (["compose", "runs", "optimize", "deploy", "monitor", "screens", "charts", "watchlists", "market"] as const).map((tab) => {
      const { unmount } = render(<ViewLoading tab={tab} />);
      const text = screen.getByTestId("view-loading").textContent;
      unmount();
      return text;
    });
    expect(names).toEqual([
      "Loading Strategies…",
      "Loading Backtests…",
      "Loading Optimize…",
      "Loading Deploy…",
      "Loading Dashboard…",
      "Loading Screens…",
      "Loading Charts…",
      "Loading Watchlists…",
      "Loading Market…",
    ]);
  });
});

/** Before any page is known, while the app's own code arrives (#1000 step 8, designer on 43b06544). */
describe("StudioLoading", () => {
  it("says SigmaRail Studio is loading, and draws no grey blocks", () => {
    const { container } = render(<StudioLoading />);
    expect(screen.getByTestId("studio-loading")).toHaveTextContent(/^Loading SigmaRail Studio…$/);
    expect(container.querySelector(".animate-pulse")).toBeNull();
  });

  it("is the app's first fallback, in place of the grey skeleton", () => {
    const initApp = readFileSync(join(__dirname, "../../app/initApp.tsx"), "utf8");
    expect(initApp).toMatch(/fallback=\{<StudioLoading \/>\}/);
    expect(initApp).not.toMatch(/Skeleton/);
  });
});

