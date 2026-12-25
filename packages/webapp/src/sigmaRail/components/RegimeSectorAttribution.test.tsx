import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import type { AttributionResponse } from "../types";
import { RegimeSectorAttribution } from "./RegimeSectorAttribution";

const mockFetchRunAttribution = jest.fn();
jest.mock("../api/backtests", () => ({
  fetchRunAttribution: (...args: unknown[]) => mockFetchRunAttribution(...args),
}));

const DATA: AttributionResponse = {
  run_id: "run-1",
  summary: { total_pnl: -2840.4, total_trades: 1200, top_sector: "Technology", top_sector_pnl: 1520.6, best_regime: "Bull (broad)" },
  regimes: [
    {
      regime: "Bull (broad)",
      description: "Most stocks above their 200-day average",
      total_pnl: 1520.6,
      total_trades: 1,
      win_trades: 1,
      win_rate: 1,
      profit_factor: null,
      avg_return_pct: 0.0123,
      expectancy: 0.4567,
    },
  ],
  sectors: [
    { sector: "Technology", total_pnl: 1520.6, total_trades: 12, win_trades: 7, win_rate: 0.5833, profit_factor: 1.4249, avg_return_pct: 0.0123, symbols: ["AAA", "BBB"] },
    { sector: "Health Care", total_pnl: -4361, total_trades: 1188, win_trades: 400, win_rate: 0.3367, profit_factor: 0.612, avg_return_pct: -0.0201, symbols: ["CCC"] },
  ],
  industries: [{ industry: "Biotechnology", sector: "Health Care", total_pnl: -4361, total_trades: 1188, win_trades: 400, win_rate: 0.3367, profit_factor: 0.612 }],
};

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // The profile's saved table preferences, so the shared table asks the server for nothing.
  client.setQueryData(["profile-preferences", "tables"], { userId: null, preferences: {} });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <RegimeSectorAttribution runId="run-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const cellsOf = (row: HTMLElement) =>
  within(row)
    .getAllByRole("cell")
    .map((c) => c.textContent);

beforeEach(() => mockFetchRunAttribution.mockResolvedValue(DATA));
afterEach(() => jest.clearAllMocks());

describe("the regime and sector attribution write values with the shared helper (#1003 step 4)", () => {
  it("writes the summary as whole, signed dollars and counts with separators, under labels in words", async () => {
    renderPanel();
    const total = (await screen.findByText("Total closed-trade P/L")).parentElement!;
    expect(total).toHaveTextContent(/^Total closed-trade P\/L−\$2,840Across 1,200 closed trades$/);
    expect(screen.getByText("Top sector").parentElement).toHaveTextContent(/^Top sectorTechnology\+\$1,521$/);
    expect(screen.getByText("Sectors traded").parentElement).toHaveTextContent(/^Sectors traded21 industry$/);
  });

  it("tells closed trades that weren't recorded, in the server's words, from a run that recorded none (#1486)", async () => {
    // Not the sentence the server serves today: only what is served can put it on the page.
    const reason = "Served reason: this run's closed trades are not known.";
    mockFetchRunAttribution.mockResolvedValue({
      run_id: "run-1",
      // A stray name on a run with no closed-trade record would be an invented value.
      summary: { total_pnl: null, total_trades: null, top_sector: "Technology", top_sector_pnl: null, best_regime: "Bull (broad)" },
      regimes: [],
      sectors: [],
      industries: [],
      reason,
    });
    const view = renderPanel();
    const total = (await screen.findByText("Total closed-trade P/L")).parentElement!;
    expect(total).toHaveTextContent(`Total closed-trade P/L—${reason}`);
    expect(screen.getByText("Top sector").parentElement).toHaveTextContent(/^Top sector——$/);
    expect(screen.getByText("Best market regime").parentElement).toHaveTextContent(/^Best market regime—Highest total P\/L of its closed trades$/);
    // No count of sectors and no industries line: an empty list isn't a count of 0.
    expect(screen.getByText("Sectors traded").parentElement).toHaveTextContent(/^Sectors traded—$/);
    expect(screen.getByTestId("regime-not-recorded")).toHaveTextContent(new RegExp(`^${reason}$`));
    expect(within(screen.getByTestId("sector-table")).getByText(reason)).toBeInTheDocument();
    expect(screen.queryByText("No closed trades with a sector")).toBeNull();
    expect(screen.queryByTestId("industry-table")).toBeNull();
    view.unmount();

    // A run that recorded none is a count of 0 with no reason, and reads as it always has.
    mockFetchRunAttribution.mockResolvedValue({
      run_id: "run-1",
      summary: { total_pnl: 0, total_trades: 0, top_sector: "—", top_sector_pnl: 0, best_regime: "—" },
      regimes: [],
      sectors: [],
      industries: [],
      reason: null,
    });
    renderPanel();
    const none = (await screen.findByText("Total closed-trade P/L")).parentElement!;
    expect(none).toHaveTextContent(/^Total closed-trade P\/L\$0Across 0 closed trades$/);
    expect(screen.getByText("Top sector").parentElement).toHaveTextContent(/^Top sector—\$0$/);
    expect(screen.getByText("Sectors traded").parentElement).toHaveTextContent(/^Sectors traded00 industries$/);
    expect(within(screen.getByTestId("sector-table")).getByText("No closed trades with a sector")).toBeInTheDocument();
    expect(screen.queryByTestId("regime-not-recorded")).toBeNull();
    expect(screen.getByTestId("regime-cards")).toBeEmptyDOMElement();
  });

  it("writes a regime's figures in words, with one trade singular and a missing ratio as the missing mark", async () => {
    renderPanel();
    const card = (await screen.findByRole("heading", { name: "Bull (broad)" })).closest("[data-testid=regime-card]") as HTMLElement;
    expect(card).toHaveTextContent("1 trade");
    expect(card).toHaveTextContent("Net P/L+$1,521");
    expect(card).toHaveTextContent("Trades won100%");
    expect(card).toHaveTextContent("Profit factor—");
    expect(card).toHaveTextContent("Average return per trade +1.2%");
    // The cards take as many columns as the panel fits, so a narrow run pane never squeezes a value.
    expect(screen.getByTestId("regime-cards")).toHaveClass("grid-cols-[repeat(auto-fill,minmax(15rem,1fr))]");
  });

  it("says what each regime means in its own words, not the first trade's breadth, and says no losses instead of the server's 99 (#1003)", async () => {
    mockFetchRunAttribution.mockResolvedValue({
      ...DATA,
      regimes: [
        // The server describes a regime by the breadth on its first trade's day, and marks a bear signal "< 40%" even at 44%.
        { ...DATA.regimes[0]!, regime: "Bear / Weak Breadth", description: "Weak Breadth (44% < 40%)", profit_factor: 99 },
      ],
      sectors: [{ ...DATA.sectors[0]!, win_rate: 1, profit_factor: 99 }],
    });
    renderPanel();
    const card = (await screen.findByRole("heading", { name: "Bear / Weak Breadth" })).closest("[data-testid=regime-card]") as HTMLElement;
    expect(card).not.toHaveTextContent("44%");
    expect(card).toHaveTextContent("Fewer than 40% of S&P 500 stocks above their 40-week average, or a bear-market signal");
    expect(card).toHaveTextContent("Profit factorno losses");
    expect(screen.getByText(/Closed trades grouped by market breadth/)).toHaveTextContent(
      "Closed trades grouped by market breadth in the week each was bought: the share of S&P 500 stocks above their 40-week average, measured weekly.",
    );
    const row = within(await screen.findByTestId("sector-table")).getAllByRole("row")[1]!;
    expect(cellsOf(row)[4]).toBe("no losses");
  });

  it("puts sectors and industries in the shared table, with written-out headers and formatted cells", async () => {
    renderPanel();
    const sectors = await screen.findByTestId("sector-table");
    // Each header without the shared table's sort glyph.
    expect(within(sectors).getAllByRole("columnheader").map((h) => h.textContent?.replace(/[↕↑↓]/g, ""))).toEqual([
      "Sector",
      "Net P/L",
      "Trades",
      "Trades won",
      "Profit factor",
      "Average return",
      "Top tickers",
    ]);
    const rows = within(sectors).getAllByRole("row").slice(1);
    expect(cellsOf(rows[0]!)).toEqual(["Technology", "+$1,521", "12", "58%", "1.42", "+1.2%", "AAA, BBB"]);
    expect(cellsOf(rows[1]!)).toEqual(["Health Care", "−$4,361", "1,188", "34%", "0.61", "−2.0%", "CCC"]);
    const industries = screen.getByTestId("industry-table");
    expect(cellsOf(within(industries).getAllByRole("row")[1]!)).toEqual(["Biotechnology", "Health Care", "−$4,361", "1,188", "34%", "0.61"]);
  });

  it("names no table or column of the database", async () => {
    renderPanel();
    await screen.findByTestId("sector-table");
    expect(document.body.textContent).not.toMatch(/market_regime_signals|PnL|GICS/);
  });
});
