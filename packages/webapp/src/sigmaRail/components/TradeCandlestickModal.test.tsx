import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";

import type { ClosedTradeItem } from "../types";
import { TradeCandlestickModal } from "./TradeCandlestickModal";

const mockFetchRunOrders = jest.fn();
const mockFetchTickerCandles = jest.fn();

jest.mock("../api/backtests", () => ({
  fetchRunOrders: (...args: unknown[]) => mockFetchRunOrders(...args),
  fetchTickerCandles: (...args: unknown[]) => mockFetchTickerCandles(...args),
}));

jest.mock("./workbench/StockIntrospectionPanel", () => ({
  StockIntrospectionPanel: () => <div data-testid="stock-panel" />,
}));

const day = (iso: string) => Math.floor(Date.parse(`${iso}T15:00:00Z`) / 1000);

// Two buys and one partial sell: 30 shares stay open at the end of the run.
const ORDERS = [
  { symbolValue: "NVDA", time: day("2024-02-06"), status: "filled", direction: "buy", fillQuantity: 40, fillPrice: 50, quantity: 40 },
  { symbolValue: "NVDA", time: day("2024-02-13"), status: "filled", direction: "buy", fillQuantity: 20, fillPrice: 60, quantity: 20 },
  { symbolValue: "NVDA", time: day("2024-02-21"), status: "filled", direction: "sell", fillQuantity: -30, fillPrice: 70, quantity: -30 },
];

// The chart's last close (120) is not the last close the run recorded (90).
const CANDLES = ["2024-02-05", "2024-02-06", "2024-02-13", "2024-02-21", "2024-02-28"].map((date, i) => ({
  date,
  open: 50 + i,
  high: 125,
  low: 45,
  close: i === 4 ? 120 : 55 + i,
  volume: 1000,
}));

const OPEN_LOT: ClosedTradeItem = {
  id: "trade-internal-id-123",
  symbol: "NVDA",
  entry_time: "2024-02-13T15:00:00Z",
  exit_time: null,
  entry_price: 60,
  current_price: 90,
  current_price_session: "2024-02-28",
  current_price_on_last_session: true,
  direction: "Long",
  quantity: 20,
  profit_loss: 600,
  return_pct: 0.5,
  is_win: true,
  status: "OPEN",
};

function renderModal(trade: ClosedTradeItem) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TradeCandlestickModal trade={trade} runId="run-abc" onClose={() => {}} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: ORDERS, count: ORDERS.length });
  mockFetchTickerCandles.mockResolvedValue({ ticker: "NVDA", source: "daily_prices", candles: CANDLES });
});

afterEach(() => jest.clearAllMocks());

it("headlines the clicked trade and labels the campaign total as secondary", async () => {
  renderModal(OPEN_LOT);
  const total = await screen.findByTestId("campaign-total");

  expect(screen.getByText("This trade, still open")).toBeInTheDocument();
  // #1003: a trade's result is signed as in the trade log; a return has one decimal.
  expect(screen.getByText("+$600.00")).toBeInTheDocument();
  expect(screen.getByText("+50.0%")).toBeInTheDocument();
  // Campaign at the run's last price 90: realized 30×(70−53.33)=500, open 30×(90−53.33)=1100.
  expect(total).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+/);
  expect(screen.getByText("Part of a NVDA campaign")).toBeInTheDocument();
  const campaign = screen.getByTestId("campaign-details");
  expect(within(campaign).getByText(/Whole NVDA campaign/)).toBeInTheDocument();
});

it("values the open lot and the campaign mark at the same price, and names it", async () => {
  renderModal(OPEN_LOT);
  const campaign = await screen.findByTestId("campaign-details");
  await waitFor(() => expect(mockFetchTickerCandles).toHaveBeenCalled());
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  const lot = screen.getByTestId("trade-details");
  expect(within(lot).getByText("$90.00")).toBeInTheDocument();
  expect(within(lot).getByText("Last close")).toBeInTheDocument();
  expect(within(lot).getByTestId("last-close-note")).toHaveTextContent(/^close on the run's last session$/);
  expect(within(campaign).getByText("$90.00")).toBeInTheDocument();
  expect(within(campaign).getByText("close on the run's last session; still open")).toBeInTheDocument();
  expect(within(campaign).getByText("Still open, at the last close")).toBeInTheDocument();
  expect(within(campaign).queryByText("$120.00")).not.toBeInTheDocument();
  expect(screen.queryByText(/Mark|the run's last price/)).not.toBeInTheDocument();
});

it("names the date of a close older than the run's last session (#1494)", async () => {
  renderModal({ ...OPEN_LOT, current_price_session: "2024-02-21", current_price_on_last_session: false });
  const campaign = await screen.findByTestId("campaign-details");
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  const lot = screen.getByTestId("trade-details");
  expect(within(lot).getByText("$90.00")).toBeInTheDocument();
  expect(within(lot).getByTestId("last-close-note")).toHaveTextContent(/^close on 21 Feb 2024, the last the run recorded$/);
  expect(within(campaign).getByText("close on 21 Feb 2024, the last the run recorded; still open")).toBeInTheDocument();
});

it.each([
  "The run's last session recorded no close for this symbol.",
  "This run has no session records, so its open lots can't be priced.",
  "A split happened while this lot was held, so its entry price and the last close may not be on the same basis.",
  "This run has no record of splits, so its open lots can't be priced.",
])("shows an unpriced open lot as unknown, with the reason beneath Last close: %s (#1494)", async (reason) => {
  renderModal({ ...OPEN_LOT, current_price: null, current_price_session: null, current_price_on_last_session: null, current_price_reason: reason, profit_loss: null, return_pct: null, is_win: null });
  const campaign = await screen.findByTestId("campaign-details");
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  const lot = screen.getByTestId("trade-details");
  expect(within(lot).getByTestId("last-close-note")).toHaveTextContent(reason);
  // Neither the entry price (60) nor the chart's last close (120) stands in for the missing close.
  expect(within(lot).getAllByText("$60.00")).toHaveLength(1);
  expect(screen.queryByText(/no price yet|entry shown/)).not.toBeInTheDocument();
  for (const id of ["trade-profit-loss", "trade-return"]) {
    expect(screen.getByTestId(id)).toHaveTextContent(/^—$/);
    expect(screen.getByTestId(id).className).toContain("text-ink-muted");
  }
  // The campaign's open part is unknown too: no total, and no $0 or chart-priced gain.
  expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
  expect(within(campaign).getByText("still open")).toBeInTheDocument();
  expect(within(campaign).queryByText("$120.00")).not.toBeInTheDocument();
  expect(within(campaign).getByText("Still open, at the last close").nextElementSibling).toHaveTextContent(/^—$/);
});

it("keeps internal paths, table names and ids inside a closed Technical details fold", async () => {
  renderModal(OPEN_LOT);
  await screen.findByTestId("campaign-details");
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  const fold = screen.getByTestId("trade-technical-details");
  expect(fold.tagName).toBe("DETAILS");
  expect(fold).not.toHaveAttribute("open");
  expect(within(fold).getByText("Technical details")).toBeInTheDocument();

  const dialog = screen.getByRole("dialog");
  const outside = dialog.cloneNode(true) as HTMLElement;
  outside.querySelector('[data-testid="trade-technical-details"]')?.remove();
  const text = outside.textContent ?? "";
  expect(text).not.toMatch(/\/api\//);
  expect(text).not.toMatch(/ClickHouse|FIFO|LEAN/);
  expect(text).not.toContain("trade-internal-id-123");
  expect(text).not.toContain("daily_prices");
  expect(fold.textContent).toContain("/api/backtests/runs/run-abc/orders");
});

it("shows a closed trade without campaign fills as the trade alone", async () => {
  mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [], count: 0 });
  renderModal({
    ...OPEN_LOT,
    exit_time: "2024-02-21T15:00:00Z",
    exit_price: 55,
    current_price: null,
    profit_loss: -100,
    return_pct: -0.0833,
    is_win: false,
    status: "CLOSED",
  });
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  expect(screen.getByText("This trade")).toBeInTheDocument();
  expect(screen.getByText("LOSS")).toBeInTheDocument();
  expect(screen.queryByTestId("campaign-total")).not.toBeInTheDocument();
  expect(screen.queryByTestId("campaign-details")).not.toBeInTheDocument();
  expect(within(screen.getByTestId("trade-details")).getByText("$55.00")).toBeInTheDocument();
});

describe("the trade chart writes values with the shared helper (#1003 step 4)", () => {
  it("writes a closed trade's result, its details and their dates as the trade log does, under labels in words", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [], count: 0 });
    renderModal({
      ...OPEN_LOT,
      exit_time: "2024-02-21T15:00:00Z",
      exit_price: 55,
      current_price: null,
      quantity: 1200,
      profit_loss: -6000,
      return_pct: -0.0833,
      mae: 7200.5,
      mfe: 1800,
      duration: "8.00:00:00",
      is_win: false,
      status: "CLOSED",
    });
    await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    expect(screen.getByText("This trade").parentElement).toHaveTextContent(/^This trade−\$6,000\.00−8\.3%$/);
    const details = screen.getByTestId("trade-details");
    expect(details).toHaveTextContent("Entry (buy)$60.0013 Feb 2024");
    expect(details).toHaveTextContent("Exit (sell)$55.0021 Feb 2024");
    expect(details).toHaveTextContent("Position size1,200 shares$72,000");
    expect(details).toHaveTextContent("Time held8 days");
    expect(details).toHaveTextContent("Worst while open−$7,200.50−10.0%");
    expect(details).toHaveTextContent("Best while open+$1,800.00+2.5%");
  });

  it("writes a worst or best while open that wasn't recorded as the missing mark, in dollars and percent alike", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [], count: 0 });
    renderModal({ ...OPEN_LOT, exit_time: "2024-02-21T15:00:00Z", exit_price: 55, current_price: null, mae: null, mfe: null, status: "CLOSED" });
    await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    const details = screen.getByTestId("trade-details");
    expect(details).toHaveTextContent("Worst while open——");
    expect(details).toHaveTextContent("Best while open——");
    expect(within(details).getByText("Worst while open")).toHaveAttribute("title", expect.stringContaining("at each day's close"));
  });

  it("gives a closed campaign's last sell at its fill price, not the chart's last close (designer, #1003)", async () => {
    // The campaign sells its last 30 shares at 75 on 27 Feb; the chart's last close is 120.
    const closing = { symbolValue: "NVDA", time: day("2024-02-27"), status: "filled", direction: "sell", fillQuantity: -30, fillPrice: 75, quantity: -30 };
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [...ORDERS, closing], count: 4 });
    renderModal({ ...OPEN_LOT, exit_time: "2024-02-27T15:00:00Z", exit_price: 75, current_price: null, status: "CLOSED" });
    const campaign = await screen.findByTestId("campaign-details");
    await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    const lastSell = within(campaign).getByText("Last sell").parentElement!;
    expect(lastSell).toHaveTextContent(/^Last sell\$75\.0027 Feb 2024$/);
  });

  it("dates each campaign fill as the page writes dates, with share counts in words", async () => {
    renderModal(OPEN_LOT);
    const fills = await screen.findByTestId("campaign-fills");
    const rows = within(fills).getAllByRole("row").slice(1, 4);
    expect(rows.map((r) => within(r).getAllByRole("cell")[0]!.textContent)).toEqual(["6 Feb 2024", "13 Feb 2024", "21 Feb 2024"]);
    expect(rows[2]).toHaveTextContent("−30$70.0030 shares");
    expect(within(fills).getAllByRole("row").at(-1)).toHaveTextContent("Bought 60 · sold 30 · 30 shares still open, not yet sold");
  });
});
