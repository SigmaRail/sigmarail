import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";

import { writeLastStrategy } from "../lib/lastStrategy";
import { strategyIrIdFromPath } from "../routes";
import type { ScreenHandoff } from "../types";
import { BacktestView } from "./BacktestView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../api/backtests");
jest.mock("../api/live");
jest.mock("../api/evidence");
jest.mock("../lib/tenantRequest", () => ({ getActiveTenantId: () => "tenant-1" }));

let finishHandoff: (() => void) | undefined;
jest.mock("./strategyV3/V3StrategyPanel", () => ({
  V3StrategyPanel: ({ onScreenHandoffDone }: { onScreenHandoffDone?: () => void }) => {
    finishHandoff = onScreenHandoffDone;
    return <div data-testid="strategy-panel" />;
  },
}));

const HANDOFF: ScreenHandoff = { id: 1, name: "High Relative Strength", query: { type: "query", version: 3 } as never };

function Address() {
  const location = useLocation();
  return <div data-testid="address">{location.pathname + location.search}</div>;
}

/** As App holds it: the strategy comes from the address, and the handoff is dropped once Strategies says it is done. */
function Strategies() {
  const [handoff, setHandoff] = useState<ScreenHandoff | null>(HANDOFF);
  const location = useLocation();
  return (
    <BacktestView
      activeTab={"compose" as never}
      onTabChange={jest.fn()}
      savedScreenId={null}
      liveSpec={null}
      routeStrategyIrId={strategyIrIdFromPath(location.pathname)}
      screenHandoff={handoff}
      onScreenHandoffDone={() => setHandoff(null)}
    />
  );
}

describe("Strategies after Screens → Use in strategy (#998 item 1)", () => {
  beforeEach(() => {
    finishHandoff = undefined;
    window.localStorage.clear();
  });

  it("stays on the new draft once the screen is taken or refused, and never reopens the last strategy", () => {
    writeLastStrategy("last-strategy");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={["/en/strategies"]}>
          <Strategies />
          <Address />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("strategy-panel")).toBeTruthy();
    // The panel is done with the screen: it opened the draft, or said why it couldn't.
    act(() => finishHandoff?.());
    expect(screen.getByTestId("strategy-panel")).toBeTruthy();
    expect(screen.getByTestId("address").textContent).not.toContain("last-strategy");
    expect(screen.getByTestId("address").textContent).toMatch(/\?new=blank$/);
  });
});
