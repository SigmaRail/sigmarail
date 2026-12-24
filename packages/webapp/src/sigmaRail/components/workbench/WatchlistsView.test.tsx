import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";

import { fetchStockIntrospection } from "../../api/screens";
import { WatchlistsView } from "./WatchlistsView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({ fetchStockIntrospection: jest.fn() }));
jest.mock("../../lib/watchlistStore", () => {
  const list = { id: "w", name: "Mine", symbols: ["GAP", "ZERO"].map((ticker) => ({ ticker, added_at: "2026-12-01" })) };
  return { useWatchlists: () => ({ watchlists: [list], activeWatchlistId: "w", activeWatchlist: list }), addRecentlyViewed: jest.fn() };
});

const SERVED: Record<string, object> = {
  GAP: {
    company_name: "Gap Co",
    as_of_kpis: { close: null, change_pct: null, rs_rating: null, volume: null, avg_vol_50d: 1000, atr_14_pct: null },
    trend_template: null,
  },
  ZERO: {
    company_name: "Zero Co",
    as_of_kpis: { close: 10, change_pct: 0, rs_rating: 1, volume: 0, avg_vol_50d: 1000, atr_14_pct: 0 },
    trend_template: { score: "0/8", passed_count: 0, all_passed: false, items: [] },
  },
};

/** One stock's cells by column heading, from the wide table (phones get cards). */
function cells(company: string): Record<string, string> {
  const table = screen.getByRole("table");
  const row = within(table).getByText(company).closest("tr")!;
  const headings = [...table.querySelectorAll("thead th")].map((th) => th.textContent!.replace(/[^\w%. ]/g, "").trim());
  return Object.fromEntries([...row.querySelectorAll("td")].map((td, i) => [headings[i], td.textContent!]));
}

it("shows a missing value as unknown and a stored zero as zero (#1102)", async () => {
  (fetchStockIntrospection as jest.Mock).mockImplementation((ticker: string) => Promise.resolve(SERVED[ticker]));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><WatchlistsView /></QueryClientProvider>);
  await within(await screen.findByRole("table")).findByText("Gap Co");

  expect(cells("Gap Co")).toMatchObject({
    Price: "—", "% Chg": "—", RS: "—", Trend: "—", "Vol vs 50d": "—", "ATR %": "—",
  });
  expect(cells("Zero Co")).toMatchObject({
    Price: "$10.00", "% Chg": "0.0%", RS: "1", Trend: "0/8", "Vol vs 50d": "0%", "ATR %": "0.0%",
  });
});
