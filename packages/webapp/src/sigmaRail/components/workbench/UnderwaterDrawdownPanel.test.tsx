import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";

import type { DrawdownResponse } from "../../types";
import { drawdownTicks, UnderwaterDrawdownPanel } from "./UnderwaterDrawdownPanel";

const mockFetchRunDrawdowns = jest.fn();
jest.mock("../../api/backtests", () => ({
  fetchRunDrawdowns: (...args: unknown[]) => mockFetchRunDrawdowns(...args),
}));

const DATA = {
  run_id: "run-1",
  series: [
    { t: 1, date: "2026-09-01", equity: 100000, peak: 100000, drawdown_pct: 0 },
    { t: 2, date: "2026-10-14", equity: 81470.25, peak: 100000, drawdown_pct: -0.18529 },
  ],
  episodes: [
    { peak_date: "2026-09-01", peak_equity: 100000, trough_date: "2026-10-14", trough_equity: 81470.25, depth_pct: -0.18529, recovery_date: null, duration_days: 1, status: "Active" },
  ],
  max_drawdown: -0.18529,
  current_drawdown: -0.0412,
  count: 2,
} as unknown as DrawdownResponse;

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // The served glossary, so the drawdown is named by its term (#1003).
  client.setQueryData(["sigmarail-glossary"], [{ id: "max_drawdown", term: "Max drawdown", definition: "…", records: [] }]);
  return render(
    <QueryClientProvider client={client}>
      <UnderwaterDrawdownPanel runId="run-1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => mockFetchRunDrawdowns.mockResolvedValue(DATA));

describe("the drawdown panel writes values with the shared helper (#1003 step 4)", () => {
  it("writes drawdowns as sizes to one decimal, named as the glossary names them", async () => {
    renderPanel();
    expect(await screen.findByText("Max drawdown 18.5%")).toBeTruthy();
    expect(screen.getByText("Now 4.1% below the peak")).toBeTruthy();
  });

  it("writes the latest point's date, drawdown and whole-dollar equity", async () => {
    renderPanel();
    const legend = await screen.findByTestId("drawdown-legend");
    expect(legend).toHaveTextContent("14 Oct 2026Drawdown 18.5%Equity $81,470 (peak $100,000)");
  });

  it("writes each episode with its dates, its depth as a size and its length, under headers in words", async () => {
    renderPanel();
    const table = await screen.findByRole("table");
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Rank",
      "Depth",
      "Peak",
      "Trough",
      "Recovered",
      "Length",
      "Status",
    ]);
    const cells = within(within(table).getAllByRole("row")[1]!)
      .getAllByRole("cell")
      .map((c) => c.textContent);
    expect(cells).toEqual(["#1", "18.5%", "1 Sep 2026", "14 Oct 2026", "—", "1 day", "Active"]);
  });
});

describe("the drawdown panel shows the summary note (#1394)", () => {
  it("shows the served note under the chart, and nothing without one", async () => {
    const note =
      "This chart uses equity from a backtest's summary. Those points can be up to about a week apart, so a short rise or fall may not show.";
    mockFetchRunDrawdowns.mockResolvedValue({ ...DATA, points_note: note });
    const { unmount } = renderPanel();
    expect(await screen.findByTestId("points-note")).toHaveTextContent(note);
    unmount();
    mockFetchRunDrawdowns.mockResolvedValue({ ...DATA, points_note: null });
    renderPanel();
    await screen.findByTestId("drawdown-legend");
    expect(screen.queryByTestId("points-note")).toBeNull();
  });
});

describe("the drawdown axis reaches the deepest drawdown (#1003 step 7)", () => {
  it("ticks on a round step from 0 to the depth, at most six ticks", () => {
    expect(drawdownTicks(-0.185)).toEqual([0, -0.05, -0.1, -0.15]);
    expect(drawdownTicks(-0.032)).toEqual([0, -0.01, -0.02, -0.03]);
    expect(drawdownTicks(-0.6)).toEqual([0, -0.2, -0.4, -0.6]);
    expect(drawdownTicks(0)).toEqual([0]);
  });
});
