import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { writeLastStrategy } from "../../lib/lastStrategy";
import { StrategiesLanding } from "./StrategiesLanding";

jest.mock("../workbench/SpecLibraryModal", () => ({
  SpecLibraryModal: ({ isOpen }: { isOpen: boolean }) => (isOpen ? <div role="dialog" aria-label="Strategy library" /> : null),
}));

function renderLanding() {
  const handlers = { onOpen: jest.fn(), onStartFromExample: jest.fn(), onNewBlank: jest.fn() };
  const view = render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <StrategiesLanding {...handlers} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...handlers, ...view };
}

beforeEach(() => window.localStorage.clear());

describe("Strategies landing (#715 C1)", () => {
  it("reopens the strategy last opened, replacing this page in history", () => {
    writeLastStrategy("strat-1");
    const { onOpen, container } = renderLanding();
    expect(onOpen).toHaveBeenCalledWith("strat-1", { replace: true });
    expect(container.textContent).toBe("");
  });

  it("with none, offers the worked example, a blank strategy and the library", () => {
    const { onOpen, onStartFromExample, onNewBlank } = renderLanding();
    expect(onOpen).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Start from the worked example" }));
    expect(onStartFromExample).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "New blank strategy" }));
    expect(onNewBlank).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Open a saved strategy from the library" }));
    expect(screen.getByRole("dialog", { name: "Strategy library" })).toBeTruthy();
  });
});
