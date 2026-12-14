import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchScreenSparklines } from "../../api/screens";
import { ScreenCards } from "./ScreenCards";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
// The network: the server answers as /api/screens/sparklines does, refusing more than 100 tickers.
jest.mock("../../api/screens", () => ({
  fetchScreenSparklines: jest.fn(async (tickers: string[], as_of: string) => {
    if (tickers.length > 100) throw new Error("At most 100 tickers may be requested.");
    return {
      as_of,
      weeks: 26,
      series: Object.fromEntries(tickers.map((t) => [t, [{ date: "2026-11-20", close: 10 }, { date: "2026-11-27", close: 11 }]])),
    };
  }),
}));

const FIELDS = { priceField: null, ratingField: null, absent: { price: null, rating: null } };
const rows = (n: number) => Array.from({ length: n }, (_, i) => ({ ticker: `T${String(i).padStart(3, "0")}` }));

function cards(n: number, client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={client}>
      <ScreenCards rows={rows(n)} asOf="2026-11-27" chartOrigin={null} open={() => undefined} fields={FIELDS} />
    </QueryClientProvider>,
  );
}

beforeEach(() => jest.mocked(fetchScreenSparklines).mockClear());

describe("the cards' price lines (#1197)", () => {
  it("draws every card's line when the grid holds more than 100 cards, asking for at most 100 tickers at a time", async () => {
    const { container } = cards(130);
    await waitFor(() => expect(container.querySelectorAll("svg polyline")).toHaveLength(130));
    expect(screen.queryByText("Chart unavailable")).toBeNull();
    const asked = jest.mocked(fetchScreenSparklines).mock.calls.map(([tickers]) => tickers);
    expect(asked.every((tickers) => tickers.length <= 100)).toBe(true);
    expect(asked.flat().sort()).toEqual(rows(130).map((r) => r.ticker));
  });

  it("asks only for the new cards' lines after Show more", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container, rerender } = cards(25, client);
    await waitFor(() => expect(container.querySelectorAll("svg polyline")).toHaveLength(25));
    jest.mocked(fetchScreenSparklines).mockClear();
    rerender(
      <QueryClientProvider client={client}>
        <ScreenCards rows={rows(50)} asOf="2026-11-27" chartOrigin={null} open={() => undefined} fields={FIELDS} />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(container.querySelectorAll("svg polyline")).toHaveLength(50));
    expect(jest.mocked(fetchScreenSparklines).mock.calls.map(([tickers]) => tickers)).toEqual([rows(50).slice(25).map((r) => r.ticker)]);
  });
});
