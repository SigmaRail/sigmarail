import { render, screen } from "@testing-library/react";
import { ViewLoading } from "./ViewLoading";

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
      "Loading Monitor…",
      "Loading Screens…",
      "Loading Charts…",
      "Loading Watchlists…",
      "Loading Market…",
    ]);
  });
});
