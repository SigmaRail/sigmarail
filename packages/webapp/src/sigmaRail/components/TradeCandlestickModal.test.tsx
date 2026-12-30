import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";

import type { ClosedTradeItem, ClosedTradesResponse } from "../types";
import { RunFactsRefusal, type TradeFactsRequest } from "../api/runFacts";
import { TradeCandlestickModal } from "./TradeCandlestickModal";
import { foxaTrade, openRow, tradeFacts } from "./workbench/tradeFacts.fixture";

const mockFetchRunOrders = jest.fn();
const mockFetchRunClosedTrades = jest.fn();
const mockFetchTickerCandles = jest.fn();
const mockFetchRunFacts = jest.fn();

jest.mock("../api/backtests", () => ({
  fetchRunOrders: (...args: unknown[]) => mockFetchRunOrders(...args),
  fetchRunClosedTrades: (...args: unknown[]) => mockFetchRunClosedTrades(...args),
  fetchTickerCandles: (...args: unknown[]) => mockFetchTickerCandles(...args),
}));

jest.mock("../api/runFacts", () => ({
  ...jest.requireActual("../api/runFacts"),
  fetchRunFacts: (...args: unknown[]) => mockFetchRunFacts(...args),
}));

jest.mock("./workbench/StockIntrospectionPanel", () => ({
  StockIntrospectionPanel: ({ decisions }: { decisions?: ReactNode }) => <div data-testid="stock-panel">{decisions}</div>,
}));

jest.mock("../lib/useAuthoring", () => ({ useAuthoring: () => null }));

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
  closeunadj: i === 4 ? 120 : 55 + i,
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

const SHARES_NOT_MATCHED = "The shares in this run's orders can't be matched to the shares it recorded holding, so this lot can't be priced.";
const NO_ENTRY_PRICE = "The run's orders show no entry price above $0 for this lot, so its gain and return are unknown.";
const NOT_EVERY_LOT = "Not every open lot of NVDA can be priced, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total. The Open lots table gives each lot's reason.";

// The symbol's other open lot: 10 shares the run can't price.
const UNKNOWN_SIBLING: ClosedTradeItem = {
  ...OPEN_LOT, id: "sibling", entry_time: "2024-02-06T15:00:00Z", entry_price: 50, quantity: 10,
  current_price: null, current_price_session: null, current_price_on_last_session: null,
  current_price_reason: SHARES_NOT_MATCHED, profit_loss: null, profit_loss_reason: SHARES_NOT_MATCHED, return_pct: null, is_win: null,
};

/** What the run serves as its open lots: every one, whichever the chart was opened from. */
function runHolds(lots: ClosedTradeItem[], splits: ClosedTradesResponse["splits"] = {}) {
  mockFetchRunClosedTrades.mockResolvedValue({ run_id: "run-abc", trades: [], open_trades: lots, splits, count: 0, open_count: lots.length });
}

/** The gain-by-bar line of the campaign. The dialog is drawn outside the test's container. */
const gainLine = () => document.querySelector("polyline");

/** The run's last session is 28 Feb, as its report says. */
function renderModal(trade: ClosedTradeItem, client = new QueryClient({ defaultOptions: { queries: { retry: false } } }), runLastSession: string | null = "2024-02-28") {
  return render(
    <QueryClientProvider client={client}>
      <TradeCandlestickModal trade={trade} runId="run-abc" runLastSession={runLastSession} onClose={() => {}} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: ORDERS, count: ORDERS.length });
  mockFetchTickerCandles.mockResolvedValue({ ticker: "NVDA", source: "daily_prices", candles: CANDLES });
  runHolds([OPEN_LOT]);
});

afterEach(() => jest.clearAllMocks());

it("headlines the clicked trade and labels the campaign total as secondary", async () => {
  renderModal(OPEN_LOT);
  const total = await screen.findByTestId("campaign-total");

  expect(screen.getByText("This trade, still open")).toBeInTheDocument();
  // #1003: a trade's result is signed as in the trade log; a return has one decimal.
  expect(screen.getByText("+$600.00")).toBeInTheDocument();
  expect(screen.getByText("+50.0%")).toBeInTheDocument();
  // Campaign at the run's last price 90: sold for 30×70=2,100, held 30×90=2,700, paid 3,200.
  await waitFor(() => expect(total).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+/));
  expect(screen.queryByTestId("campaign-not-priced")).not.toBeInTheDocument();
  expect(screen.getByText("Part of the NVDA campaign")).toBeInTheDocument();
  const campaign = screen.getByTestId("campaign-details");
  expect(within(campaign).getByText(/Whole NVDA campaign/)).toBeInTheDocument();
});

it("scrolls the chart and the review as one column below 1280 px, and as two columns only from there (#1559)", async () => {
  renderModal(OPEN_LOT);
  const body = await screen.findByTestId("trade-window-body");
  const review = screen.getByRole("complementary", { name: "NVDA historical strategy review" });
  // Without a breakpoint only the body scrolls; neither part has a height or a scroll of its own.
  const unprefixed = (el: Element) => el.className.split(/\s+/).filter((c) => !c.includes(":") && /^(overflow|order|h-|max-h|min-h|grid)/.test(c));
  expect(unprefixed(body)).toEqual(["min-h-0", "overflow-y-auto"]);
  expect(unprefixed(screen.getByTestId("trade-window-chart"))).toEqual([]);
  expect(unprefixed(review)).toEqual([]);
  expect(body.className.split(/\s+/).filter((c) => /^(sm|md|lg):/.test(c))).toEqual([]);
  expect(body).toHaveClass("xl:grid", "xl:overflow-hidden");
  expect(body.firstElementChild).toBe(screen.getByTestId("trade-window-chart"));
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
  expect(within(campaign).getByText("Held, at the last close")).toBeInTheDocument();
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
  "The run's last close for NVDA is from before its split on 13 Feb 2024, so this lot can't be priced.",
  "This run has no record of splits, so its open lots can't be priced.",
  SHARES_NOT_MATCHED,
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
  expect(within(campaign).getByTestId("campaign-last-close-note")).toHaveTextContent(reason);
  expect(within(campaign).getByText("not priced")).toBeInTheDocument();
  expect(screen.getByTestId("campaign-not-priced")).toHaveTextContent(NOT_EVERY_LOT);
  expect(within(campaign).queryByText("$120.00")).not.toBeInTheDocument();
  expect(within(campaign).getByText("Held, at the last close").nextElementSibling).toHaveTextContent(/^—$/);
});

it("doesn't price the campaign of a priced lot whose symbol has an open lot that can't be priced (#1494)", async () => {
  // The chart is opened from the priced lot; only the run's own list of open lots names the other.
  runHolds([OPEN_LOT, UNKNOWN_SIBLING, { ...UNKNOWN_SIBLING, id: "other", symbol: "AMD", profit_loss: 5 }]);
  renderModal(OPEN_LOT);
  const campaign = await screen.findByTestId("campaign-details");
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
  await waitFor(() => expect(screen.getByTestId("campaign-not-priced")).toHaveTextContent(NOT_EVERY_LOT));

  // The opened lot is still priced: its gain, its close and the close's note.
  expect(screen.getByTestId("trade-profit-loss")).toHaveTextContent(/^\+\$600\.00$/);
  expect(within(screen.getByTestId("trade-details")).getByTestId("last-close-note")).toHaveTextContent(/^close on the run's last session$/);
  expect(within(campaign).getByText("$90.00")).toBeInTheDocument();
  expect(within(campaign).getByTestId("campaign-last-close-note")).toHaveTextContent(/^close on the run's last session; still open$/);
  // Shares left, average buy price, sold for, held, total and return are unknown, in the neutral colour.
  expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
  for (const id of ["campaign-average-buy-price", "campaign-sold-for"]) {
    expect(within(campaign).getByTestId(id)).toHaveTextContent(/^—$/);
    expect(within(campaign).getByTestId(id).className).toContain("text-ink-muted");
  }
  const stillOpen = within(campaign).getByText("Held, at the last close").nextElementSibling!;
  expect(stillOpen).toHaveTextContent(/^—$/);
  expect(stillOpen.nextElementSibling).toHaveTextContent(/^not priced$/);
  // Money in, the fills and the dates stay: 40 × $50 + 20 × $60 = $3,200.
  expect(within(campaign).getByText("60 in / 30 out")).toBeInTheDocument();
  expect(within(campaign).getByText("— left · $3,200.00 paid")).toBeInTheDocument();
  expect(within(campaign).getByText("6 Feb 2024 → open")).toBeInTheDocument();
  // The fills table counts what the orders bought and sold, and no shares left either.
  const fillRows = within(screen.getByTestId("campaign-fills")).getAllByRole("row");
  expect(fillRows).toHaveLength(5);
  expect(fillRows[3]).toHaveTextContent(/−30\$70\.00—$/);
  expect(fillRows[4]).toHaveTextContent(/^Bought 60 · sold 30Net —$/);
  expect(gainLine()).toBeNull();
  expect(screen.queryByText(/gain:|loss:/i)).not.toBeInTheDocument();
});

it("prices the campaign and draws its gain by bar when only another symbol's lot is unknown", async () => {
  runHolds([OPEN_LOT, { ...UNKNOWN_SIBLING, symbol: "AMD" }]);
  renderModal(OPEN_LOT);
  const campaign = await screen.findByTestId("campaign-details");
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+/));
  // Average buy price (40 × 50 + 20 × 60) / 60 = $53.33; sold for 30 × 70 = $2,100.00.
  expect(within(campaign).getByTestId("campaign-average-buy-price")).toHaveTextContent(/^\$53\.33$/);
  expect(within(campaign).getByTestId("campaign-sold-for")).toHaveTextContent(/^\$2,100\.00$/);
  expect(within(campaign).getByText("30 left · $3,200.00 paid")).toBeInTheDocument();
  expect(within(campaign).getByText("not a stop — test ended")).toBeInTheDocument();
  expect(screen.queryByTestId("campaign-not-priced")).not.toBeInTheDocument();
  expect(gainLine()).not.toBeNull();
});

it("shows the last close of a lot with no entry price, and says beneath its gain why that is unknown (#1494)", async () => {
  const lot = { ...OPEN_LOT, entry_price: 0, profit_loss: null, profit_loss_reason: NO_ENTRY_PRICE, return_pct: null, is_win: null };
  runHolds([lot]);
  renderModal(lot);
  await screen.findByTestId("campaign-details");
  await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());

  const details = screen.getByTestId("trade-details");
  expect(within(details).getByText("$90.00")).toBeInTheDocument();
  expect(within(details).getByTestId("last-close-note")).toHaveTextContent(/^close on the run's last session$/);
  for (const id of ["trade-profit-loss", "trade-return"]) expect(screen.getByTestId(id)).toHaveTextContent(/^—$/);
  expect(screen.getByTestId("trade-gain-reason")).toHaveTextContent(NO_ENTRY_PRICE);
  // It counts as a lot that isn't priced, so the campaign box isn't either.
  expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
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

describe("a campaign whose symbol split during the run (#1499)", () => {
  const order = (date: string, quantity: number, price: number) => ({
    symbolValue: "NVDA", time: day(date), status: "filled", direction: quantity > 0 ? "buy" : "sell",
    fillQuantity: quantity, fillPrice: price, quantity,
  });
  const split = (session: string, split_factor: number | null, quantity_after: number | null, part_share_price: number | null = null) => ({
    session, split_factor, quantity_after, part_share_price,
  });
  const TWO_FOR_ONE = { NVDA: [split("2024-02-13", 0.5, 200)] };
  // 100 bought at $40, the 2-for-1 split, 200 sold at $21: $4,200 out for $4,000 in.
  const BOUGHT_SPLIT_SOLD = [order("2024-02-06", 100, 40), order("2024-02-21", -200, 21)];
  const CLOSED: ClosedTradeItem = {
    ...OPEN_LOT, entry_time: "2024-02-06T15:00:00Z", entry_price: 40, quantity: 100, exit_time: "2024-02-21T15:00:00Z",
    exit_price: 21, current_price: null, profit_loss: 200, return_pct: 0.05, status: "CLOSED",
  };
  const NO_SPLIT_RECORD = "This run has no record of splits, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.";
  const NOT_MATCHED = "The shares in this run's orders can't be matched to the shares it recorded holding, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.";
  const AS_TRADED = "Each row shows shares and price as traded. Bought, sold and Net are counted in the shares as they were after the last split in this table.";
  const fillRows = () => within(screen.getByTestId("campaign-fills")).getAllByRole("row");

  it("reads a closed campaign's $200 gain with nothing left, and lists the split between the fills it separates", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: BOUGHT_SPLIT_SOLD, count: 2 });
    runHolds([], TWO_FOR_ONE);
    renderModal(CLOSED);
    const campaign = await screen.findByTestId("campaign-details");
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$200\.00 \(\+5.0%\)$/));
    expect(within(campaign).getByTestId("campaign-average-buy-price")).toHaveTextContent(/^\$20\.00$/);
    expect(within(campaign).getByTestId("campaign-sold-for")).toHaveTextContent(/^\$4,200\.00$/);
    expect(within(campaign).getByText("200 in / 200 out")).toBeInTheDocument();
    expect(within(campaign).getByText("0 left · $4,000.00 paid")).toBeInTheDocument();
    expect(within(campaign).getByText("no shares held")).toBeInTheDocument();
    // The fills stay as they traded; the split's row shows the 200 shares the run recorded after it.
    const rows = fillRows();
    expect(rows).toHaveLength(5);
    expect(rows[1]).toHaveTextContent(/\+100\$40\.00100 shares$/);
    expect(rows[2]).toHaveTextContent(/^13 Feb 2024Split200 shares$/);
    expect(rows[2]).not.toHaveAttribute("title");
    expect(rows[3]).toHaveTextContent(/−200\$21\.000 shares$/);
    expect(rows[4]).toHaveTextContent(/^Bought 200 · sold 200 · flatNet 0 shares$/);
    expect(screen.getByTestId("campaign-fills-split-note").textContent).toBe(AS_TRADED);
    for (const id of ["campaign-not-priced", "campaign-basis-unknown", "campaign-part-share"]) expect(screen.queryByTestId(id)).not.toBeInTheDocument();
  });

  it("gives a priced open lot's campaign its average buy price, sales and shares held across an earlier split", async () => {
    // Then 50 bought at $22 and held: the run's last close is $90.
    const orders = [...BOUGHT_SPLIT_SOLD, order("2024-02-28", 50, 22)];
    const held: ClosedTradeItem = { ...OPEN_LOT, entry_time: "2024-02-28T15:00:00Z", entry_price: 22, quantity: 50, profit_loss: 3400, return_pct: 3.0909 };
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: 3 });
    runHolds([held], TWO_FOR_ONE);
    renderModal(held);
    const campaign = await screen.findByTestId("campaign-details");
    // $5,100 in over 250 shares is $20.40; sold for $4,200; held 50 × 90 = $4,500;
    // $3,600 in all, 3,600 / 5,100 = 70.6%.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$3,600\.00 \(\+70.6%\)$/));
    expect(within(campaign).getByTestId("campaign-average-buy-price")).toHaveTextContent(/^\$20\.40$/);
    expect(within(campaign).getByTestId("campaign-sold-for")).toHaveTextContent(/^\$4,200\.00$/);
    expect(within(campaign).getByText("Held, at the last close").nextElementSibling).toHaveTextContent(/^\$4,500\.00$/);
    expect(within(campaign).getByText("250 in / 200 out")).toBeInTheDocument();
    expect(within(campaign).getByText("50 left · $5,100.00 paid")).toBeInTheDocument();
    expect(fillRows().at(-1)).toHaveTextContent(/^Bought 250 · sold 200 · 50 shares still open, not yet soldNet 50 shares$/);
    // The lot was bought after the split: nothing to say about what it was bought as.
    expect(screen.queryByTestId("restated-lot-note")).not.toBeInTheDocument();
  });

  it("counts the half share a 3-for-2 paid out in cash as sold, and says so", async () => {
    // 7 bought at $30 are 10.5; the run held 10 and was paid 0.5 × $21.00 = $10.50; 10 sold at $21.
    const orders = [order("2024-02-06", 7, 30), order("2024-02-21", -10, 21)];
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: 2 });
    runHolds([], { NVDA: [split("2024-02-13", 2 / 3, 10, 21)] });
    renderModal({ ...CLOSED, entry_price: 30, quantity: 7, profit_loss: 0, return_pct: 0 });
    const campaign = await screen.findByTestId("campaign-details");
    // $210 in over 10.5 shares is $20.00; sold for 210 + 10.50 = $220.50; $10.50 more than paid, 5%.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$10\.50 \(\+5.0%\)$/));
    expect(within(campaign).getByTestId("campaign-average-buy-price")).toHaveTextContent(/^\$20\.00$/);
    expect(within(campaign).getByTestId("campaign-sold-for")).toHaveTextContent(/^\$220\.50$/);
    expect(within(campaign).getByText("10.5 in / 10.5 out")).toBeInTheDocument();
    expect(within(campaign).getByText("0 left · $210.00 paid")).toBeInTheDocument();
    const paid = "The split on 13 Feb 2024 left 0.5 of a share, which the run paid out in cash at $21.00 a share. That payment is not a fill, and it is counted in the gains here.";
    expect(screen.getByTestId("campaign-part-share").textContent).toBe(paid);
    const rows = fillRows();
    expect(rows[2]).toHaveTextContent(/^13 Feb 2024Split10 shares$/);
    expect(rows[2]).toHaveAttribute("title", paid);
    expect(rows[3]).toHaveTextContent(/−10\$21\.000 shares$/);
    expect(rows[4]).toHaveTextContent(/^Bought 10\.5 · sold 10\.5 · flatNet 0 shares$/);
    expect(screen.getByTestId("campaign-fills-split-note").textContent).toBe(`${AS_TRADED} Sold includes the 0.5 of a share paid out in cash.`);
  });

  it("says a whole share paid out as 1 share", async () => {
    // As stored: 3 shares at 38-for-1 are 114, and the run recorded 113; the share was paid at $10.00.
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [order("2024-02-06", 3, 380)], count: 1 });
    const held: ClosedTradeItem = {
      ...OPEN_LOT, entry_time: "2024-02-06T15:00:00Z", entry_price: 10, quantity: 113, current_price: 12, profit_loss: 226, return_pct: 0.2,
      restated_from: { quantity: 3, entry_price: 380, splits: ["2024-02-13"], paid_out: [{ session: "2024-02-13", shares: 1 }] },
    };
    runHolds([held], { NVDA: [split("2024-02-13", 1 / 38, 113, 10)] });
    renderModal(held);
    await screen.findByTestId("campaign-details");
    const paid = "The split on 13 Feb 2024 left 1 share, which the run paid out in cash at $10.00 a share. That payment is not a fill, and it is counted in the gains here.";
    await waitFor(() => expect(screen.getByTestId("campaign-part-share").textContent).toBe(paid));
    // $1,140 in over 114 shares is $10.00; the share paid $10.00: no gain; 113 × (12 − 10) = $226.
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$226\.00 \(\+19.8%\)$/);
    expect(screen.getByText("114 in / 1 out")).toBeInTheDocument();
    expect(fillRows()[2]).toHaveTextContent(/^13 Feb 2024Split113 shares$/);
    expect(screen.getByTestId("campaign-fills-split-note").textContent).toBe(`${AS_TRADED} Sold includes the 1 share paid out in cash.`);
    // The opened lot says what it was bought as, beneath its entry figures.
    const lot = screen.getByTestId("trade-details");
    expect(within(lot).getByTestId("restated-lot-note").textContent).toBe(
      "Bought as 3 shares at $380.00. The split on 13 Feb 2024 made that $10.00 a share, and 113 shares of this lot are still held. The split on 13 Feb 2024 paid out 1 share of this lot in cash.",
    );
    expect(within(lot).getByText("113 shares")).toBeInTheDocument();
  });

  it("leaves a campaign that ended before a later split as it traded, with no split row", async () => {
    // 100 bought at $40 and sold at $50: $1,000 on $4,000. The 2-for-1 came after.
    const orders = [order("2024-02-06", 100, 40), order("2024-02-13", -100, 50)];
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: 2 });
    runHolds([], { NVDA: [split("2024-02-21", 0.5, 0)] });
    renderModal({ ...CLOSED, exit_time: "2024-02-13T15:00:00Z", exit_price: 50, profit_loss: 1000, return_pct: 0.25 });
    const campaign = await screen.findByTestId("campaign-details");
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,000\.00 \(\+25.0%\)$/));
    expect(within(campaign).getByTestId("campaign-average-buy-price")).toHaveTextContent(/^\$40\.00$/);
    expect(within(campaign).getByText("100 in / 100 out")).toBeInTheDocument();
    expect(fillRows()).toHaveLength(4);
    expect(fillRows()[3]).toHaveTextContent(/^Bought 100 · sold 100 · flatNet 0 shares$/);
    expect(screen.queryByTestId("campaign-split-row")).not.toBeInTheDocument();
    expect(screen.queryByTestId("campaign-fills-split-note")).not.toBeInTheDocument();
  });

  it.each([
    ["the run has no record of splits", null, NO_SPLIT_RECORD],
    ["a split after the first fill has no recorded size", { NVDA: [split("2024-02-13", null, 200)] }, NOT_MATCHED],
    ["the run recorded holding more shares than its orders make", { NVDA: [split("2024-02-13", 0.5, 201)] }, NOT_MATCHED],
    ["the run recorded no count of shares after the split", { NVDA: [split("2024-02-13", 0.5, null)] }, NOT_MATCHED],
  ])("shows a closed campaign's shares, average buy price, sales and gains as unknown when %s", async (_why, splits, words) => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: BOUGHT_SPLIT_SOLD, count: 2 });
    runHolds([], splits);
    renderModal(CLOSED);
    const campaign = await screen.findByTestId("campaign-details");
    await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    // The reason is read from the run, so it is there only once the run's splits are.
    expect((await screen.findByTestId("campaign-basis-unknown")).textContent).toBe(words);
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    for (const id of ["campaign-average-buy-price", "campaign-sold-for"]) expect(within(campaign).getByTestId(id)).toHaveTextContent(/^—$/);
    // 100 and 200 are not shares of one kind: neither count is shown.
    expect(within(campaign).getByText("— in / — out")).toBeInTheDocument();
    expect(within(campaign).getByText("— left · $4,000.00 paid")).toBeInTheDocument();
    const rows = fillRows();
    expect(rows).toHaveLength(4);
    expect(rows[3]).toHaveTextContent(/^Bought — · sold —Net —$/);
    expect(screen.queryByTestId("campaign-split-row")).not.toBeInTheDocument();
    expect(screen.queryByTestId("campaign-fills-split-note")).not.toBeInTheDocument();
    expect(gainLine()).toBeNull();
    // A bar inside the campaign reads the dash, not as a bar before the entry; a bar before it still does.
    // The bars are 5, 6, 13, 21 and 28 Feb; the campaign runs from the 6th to the 21st.
    const bars = document.querySelectorAll("svg g.cursor-pointer");
    expect(bars).toHaveLength(5);
    fireEvent.mouseEnter(bars[2]!);
    expect(screen.getByTestId("hover-gain-unknown")).toHaveTextContent(/^—$/);
    expect(screen.queryByText("Pre-entry base setup candle")).not.toBeInTheDocument();
    fireEvent.mouseEnter(bars[0]!);
    expect(screen.getByText("Pre-entry base setup candle")).toBeInTheDocument();
    expect(screen.queryByTestId("hover-gain-unknown")).not.toBeInTheDocument();
    // The clicked trade is the run's own record and stays.
    expect(screen.getByTestId("trade-profit-loss")).toHaveTextContent(/^\+\$200\.00$/);
  });

  it("says nothing about why the box isn't priced until the run's splits are read", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: BOUGHT_SPLIT_SOLD, count: 2 });
    mockFetchRunClosedTrades.mockReturnValue(new Promise(() => {}));
    renderModal(CLOSED);
    const campaign = await screen.findByTestId("campaign-details");
    await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    expect(within(campaign).getByText("— in / — out")).toBeInTheDocument();
    expect(screen.queryByTestId("campaign-basis-unknown")).not.toBeInTheDocument();
    expect(screen.queryByTestId("campaign-lots-not-loaded")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Try again|Trying again/ })).not.toBeInTheDocument();
  });

  it("says a part share was paid at a price the run didn't record, and keeps the lot priced", async () => {
    // 7 at $30 through a 3-for-2 are 10.5 and the run recorded 10: half a share, no price recorded.
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [order("2024-02-06", 7, 30)], count: 1 });
    const held: ClosedTradeItem = {
      ...OPEN_LOT, entry_time: "2024-02-06T15:00:00Z", entry_price: 20, quantity: 10, current_price: 25, profit_loss: 50, return_pct: 0.25,
      restated_from: { quantity: 7, entry_price: 30, splits: ["2024-02-13"], paid_out: [{ session: "2024-02-13", shares: 0.5 }] },
    };
    runHolds([held], { NVDA: [split("2024-02-13", 2 / 3, 10)] });
    renderModal(held);
    const campaign = await screen.findByTestId("campaign-details");
    await waitFor(() =>
      expect(screen.getByTestId("campaign-basis-unknown").textContent).toBe(
        "The split on 13 Feb 2024 paid out 0.5 of a share in cash and this run has no record of its price, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.",
      ),
    );
    expect(screen.queryByText(NOT_MATCHED)).not.toBeInTheDocument();
    expect(screen.queryByTestId("campaign-part-share")).not.toBeInTheDocument();
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    expect(within(campaign).getByText("— in / — out")).toBeInTheDocument();
    // The lot is the run's own record: 10 x (25 - 20) = $50.00.
    expect(screen.getByTestId("trade-profit-loss")).toHaveTextContent(/^\+\$50\.00$/);
    expect(within(screen.getByTestId("trade-details")).getByTestId("restated-lot-note").textContent).toBe(
      "Bought as 7 shares at $30.00. The split on 13 Feb 2024 made that $20.00 a share, and 10 shares of this lot are still held. The split on 13 Feb 2024 paid out 0.5 of a share of this lot in cash.",
    );
  });

  it("gives a part share with no recorded price in its own split's shares, whatever split came after", async () => {
    // 7 at $30 through a 3-for-2 are 10.5, recorded 10; a 2-for-1 then makes the 10 into 20.
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [order("2024-02-06", 7, 30)], count: 1 });
    const held: ClosedTradeItem = {
      ...OPEN_LOT, entry_time: "2024-02-06T15:00:00Z", entry_price: 10, quantity: 20, current_price: 12, profit_loss: 40, return_pct: 0.2,
      restated_from: { quantity: 7, entry_price: 30, splits: ["2024-02-13", "2024-02-21"], paid_out: [{ session: "2024-02-13", shares: 0.5 }] },
    };
    runHolds([held], { NVDA: [split("2024-02-13", 2 / 3, 10), split("2024-02-21", 0.5, 20)] });
    renderModal(held);
    await waitFor(() =>
      expect(screen.getByTestId("campaign-basis-unknown").textContent).toBe(
        "The split on 13 Feb 2024 paid out 0.5 of a share in cash and this run has no record of its price, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.",
      ),
    );
  });

  it("puts the failed request first, then the lot that can't be priced, then the shares that can't be matched", async () => {
    // A lot the run can't price, in a run with no record of splits.
    const unknown: ClosedTradeItem = { ...UNKNOWN_SIBLING, id: OPEN_LOT.id };
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [order("2024-02-06", 10, 50)], count: 1 });
    mockFetchRunClosedTrades.mockResolvedValue({ run_id: "run-abc", trades: [], open_trades: [unknown], splits: null, count: 0, open_count: 1 });
    const { unmount } = renderModal(unknown);
    await waitFor(() => expect(screen.getByTestId("campaign-not-priced").textContent).toBe(NOT_EVERY_LOT));
    expect(screen.queryByTestId("campaign-basis-unknown")).not.toBeInTheDocument();
    unmount();
    // The same lot when the request fails: only the failed request is named.
    mockFetchRunClosedTrades.mockReset();
    mockFetchRunClosedTrades.mockRejectedValue(new Error("503"));
    renderModal(unknown);
    await screen.findByTestId("campaign-lots-not-loaded");
    for (const id of ["campaign-not-priced", "campaign-basis-unknown"]) expect(screen.queryByTestId(id)).not.toBeInTheDocument();
  });

  it("keeps the figures it has read when asking again fails", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: BOUGHT_SPLIT_SOLD, count: 2 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // Read long ago, so opening the chart asks again; that request fails.
    client.setQueryData(
      ["backtest-closed-trades", "run-abc"],
      { run_id: "run-abc", trades: [], open_trades: [], splits: TWO_FOR_ONE, count: 0, open_count: 0 },
      { updatedAt: 1 },
    );
    mockFetchRunClosedTrades.mockReset();
    mockFetchRunClosedTrades.mockRejectedValue(new Error("503"));
    renderModal(CLOSED, client);
    await waitFor(() => expect(client.getQueryState(["backtest-closed-trades", "run-abc"])?.status).toBe("error"));
    expect(mockFetchRunClosedTrades).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$200\.00 \(\+5\.0%\)$/);
    expect(screen.queryByTestId("campaign-lots-not-loaded")).not.toBeInTheDocument();
  });

  it("says the run's open lots and splits couldn't be loaded, and asks again on Try again", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: BOUGHT_SPLIT_SOLD, count: 2 });
    mockFetchRunClosedTrades.mockReset();
    mockFetchRunClosedTrades.mockRejectedValueOnce(new Error("503"));
    mockFetchRunClosedTrades.mockResolvedValue({ run_id: "run-abc", trades: [], open_trades: [], splits: TWO_FOR_ONE, count: 0, open_count: 0 });
    renderModal(CLOSED);
    const failed = await screen.findByTestId("campaign-lots-not-loaded");
    expect(failed.querySelector("span")!.textContent).toBe(
      "This run's open lots and splits couldn't be loaded, so this box doesn't show the campaign's shares left, average buy price, sales, gains or total.",
    );
    expect(screen.queryByTestId("campaign-basis-unknown")).not.toBeInTheDocument();
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    expect(mockFetchRunClosedTrades).toHaveBeenCalledTimes(1);
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    // Read this time: $4,200 out for $4,000 in over the 200 shares the 100 became.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$200\.00 \(\+5\.0%\)$/));
    expect(mockFetchRunClosedTrades).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId("campaign-lots-not-loaded")).not.toBeInTheDocument();
  });

  describe("a bar's gain when the prices served are adjusted for splits after the campaign", () => {
    const DATES = ["2024-02-05", "2024-02-06", "2024-02-13", "2024-02-21", "2024-02-28"];
    /** Bars that traded at `raw`, served adjusted by `adjust` (one number, or one a bar). */
    const served = (raw: number[], adjust: number | number[], unadjusted = true) =>
      raw.map((close, i) => {
        const by = Array.isArray(adjust) ? adjust[i]! : adjust;
        return {
          date: DATES[i]!, open: close * by, high: (close + 2) * by, low: (close - 2) * by, close: close * by,
          volume: 1000, closeunadj: unadjusted ? close : null,
        };
      });
    const BOUGHT_SOLD = [order("2024-02-06", 100, 40), order("2024-02-21", -100, 50)];
    const RAW = [39, 41, 45, 50, 52];
    const SPLIT_RAW = [39, 41, 20.5, 21, 22];
    const open = async (orders: unknown[], candles: unknown[], splits: ClosedTradesResponse["splits"], trade: ClosedTradeItem, lots: ClosedTradeItem[] = []) => {
      mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: orders.length });
      mockFetchTickerCandles.mockResolvedValue({ ticker: "NVDA", source: "daily_prices", candles });
      runHolds(lots, splits);
      renderModal(trade);
      await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    };
    const bar = (i: number) => document.querySelectorAll("svg g.cursor-pointer")[i]!;
    /** Where the buy of 6 Feb is drawn, and the top and bottom of that day's bar. */
    const buyMarker = () => {
      const label = [...document.querySelectorAll("svg text")].find((text) => text.textContent === "TEST +100")!;
      const y = Number(/, (.+)\)/.exec(label.parentElement!.getAttribute("transform")!)![1]);
      const wick = bar(1).querySelector("line")!;
      return { y, top: Number(wick.getAttribute("y1")), bottom: Number(wick.getAttribute("y2")) };
    };
    const TRADE: ClosedTradeItem = { ...CLOSED, exit_price: 50, profit_loss: 1000, return_pct: 0.25 };
    // The run records a trade's entry in the shares of its exit: $40 for one is $20 for each of two.
    const SPLIT_TRADE: ClosedTradeItem = { ...CLOSED, entry_price: 20, quantity: 200 };

    it.each([
      // 100 x $45 - $4,000 = $500, 12.5%, whatever split came later.
      ["no split", BOUGHT_SOLD, served(RAW, 1), {}, TRADE, /^Campaign gain:\+\$500\.00\(\+12\.5%\)· 100 shares held$/, "$45.00"],
      ["a 2-for-1 after the run ended", BOUGHT_SOLD, served(RAW, 0.5), {}, TRADE, /^Campaign gain:\+\$500\.00\(\+12\.5%\)· 100 shares held$/, "$45.00"],
      ["a 1-for-10 reverse split after the run ended", BOUGHT_SOLD, served(RAW, 10), {}, TRADE, /^Campaign gain:\+\$500\.00\(\+12\.5%\)· 100 shares held$/, "$45.00"],
      ["a 2-for-1 the run recorded after the campaign ended", BOUGHT_SOLD, served([39, 41, 45, 50, 26], [0.5, 0.5, 0.5, 0.5, 1]),
        { NVDA: [split("2024-02-28", 0.5, 0)] }, TRADE, /^Campaign gain:\+\$500\.00\(\+12\.5%\)· 100 shares held$/, "$45.00"],
      // Spin-offs adjusted the stored closes on 13 and 21 Feb: each bar is still worth what it traded at.
      ["adjustments inside the campaign that are no split", BOUGHT_SOLD, served(RAW, [0.64, 0.64, 0.8, 1, 1]), {}, TRADE,
        /^Campaign gain:\+\$500\.00\(\+12\.5%\)· 100 shares held$/, "$45.00"],
      // 200 x $20.50 - $4,000 = $100, 2.5%.
      ["a 2-for-1 inside the campaign", BOUGHT_SPLIT_SOLD, served(SPLIT_RAW, [0.5, 0.5, 1, 1, 1]), TWO_FOR_ONE, SPLIT_TRADE,
        /^Campaign gain:\+\$100\.00\(\+2\.5%\)· 200 shares held$/, "$20.50"],
      ["a 2-for-1 inside the campaign and another after the run", BOUGHT_SPLIT_SOLD, served(SPLIT_RAW, [0.25, 0.25, 0.5, 0.5, 0.5]), TWO_FOR_ONE, SPLIT_TRADE,
        /^Campaign gain:\+\$100\.00\(\+2\.5%\)· 200 shares held$/, "$20.50"],
    ])("reads the gain in the campaign's shares and draws the buy on its bar: %s", async (_case, orders, candles, splits, trade, gain, close) => {
      await open(orders, candles, splits, trade);
      await waitFor(() => expect(gainLine()).not.toBeNull());
      fireEvent.mouseEnter(bar(2));
      const badge = screen.getByText("Campaign gain:").parentElement!;
      expect(badge).toHaveTextContent(gain);
      expect(badge.parentElement).toHaveTextContent(`C: ${close}`);
      const marker = buyMarker();
      expect(marker.y).toBeGreaterThan(marker.top);
      expect(marker.y).toBeLessThan(marker.bottom);
      expect(screen.queryByText(/Synthetic Test Record/)).not.toBeInTheDocument();
    });

    it("values the shares a closed trade's campaign still holds at the run's recorded close, with a split after the run", async () => {
      // 100 at $40, 50 sold at $50, 50 left at $51: 2,500 + 2,550 - 4,000 = $1,050, 26.3%. The bar closed at $52.
      const lot = { ...OPEN_LOT, entry_time: "2024-02-06T15:00:00Z", entry_price: 40, quantity: 50, current_price: 51, profit_loss: 550 };
      await open([order("2024-02-06", 100, 40), order("2024-02-21", -50, 50)], served(RAW, 0.5), {}, { ...TRADE, quantity: 50, profit_loss: 500 }, [lot]);
      await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,050\.00 \(\+26\.3%\)$/));
    });

    it("reads a dash and draws no line when the prices have no as-traded close", async () => {
      await open(BOUGHT_SOLD, served(RAW, 0.5, false), {}, TRADE);
      await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,000\.00/));
      fireEvent.mouseEnter(bar(2));
      expect(screen.getByTestId("hover-gain-unknown")).toHaveTextContent(/^—$/);
      expect(gainLine()).toBeNull();
    });

    it("draws the buy on its bar as it traded when the run has no record of splits", async () => {
      await open(BOUGHT_SOLD, served(RAW, 0.5), null, TRADE);
      expect(await screen.findByTestId("campaign-basis-unknown")).toHaveTextContent(NO_SPLIT_RECORD);
      const marker = buyMarker();
      expect(marker.y).toBeGreaterThan(marker.top);
      expect(marker.y).toBeLessThan(marker.bottom);
      expect(gainLine()).toBeNull();
    });

    it("values each bar of a closed trade in a run with no stored orders", async () => {
      // 100 bought at $60, the bar at $57: 100 x -3 = -$300, -5%.
      const trade: ClosedTradeItem = { ...CLOSED, entry_price: 60, exit_price: 58, profit_loss: -200, return_pct: -0.0333, is_win: false };
      await open([], served([59, 61, 57, 58, 59], 0.5), {}, trade);
      await waitFor(() => {
        fireEvent.mouseEnter(bar(2));
        expect(screen.getByText("Trade loss:").parentElement).toHaveTextContent(/^Trade loss:[-−]\$300\.00\([-−]5\.0%\)· 100 shares at \$60\.00$/);
      });
      expect(screen.queryByTestId("hover-gain-unknown")).not.toBeInTheDocument();
    });

    it("reads a dash for such a trade when the run has no record of splits", async () => {
      await open([], served(RAW, 1), null, TRADE);
      fireEvent.mouseEnter(bar(2));
      expect(screen.getByTestId("hover-gain-unknown")).toHaveTextContent(/^—$/);
      expect(screen.queryByTestId("campaign-details")).not.toBeInTheDocument();
    });

    /** The y of a price on the chart, read off a bar whose high and low are known. */
    const yOf = (price: number, i: number, high: number, low: number) => {
      const wick = bar(i).querySelector("line")!;
      const [top, bottom] = [Number(wick.getAttribute("y1")), Number(wick.getAttribute("y2"))];
      return top + ((high - price) / (high - low)) * (bottom - top);
    };

    it("draws no entry line for a price in later shares when the run has no record of splits", async () => {
      // The entry is recorded as $20 in the shares of the exit; its bar traded at $41, before the 2-for-1.
      await open(BOUGHT_SPLIT_SOLD, served(SPLIT_RAW, [0.5, 0.5, 1, 1, 1]), null, SPLIT_TRADE);
      expect(await screen.findByTestId("campaign-basis-unknown")).toHaveTextContent(NO_SPLIT_RECORD);
      expect(screen.queryByTestId("entry-level")).not.toBeInTheDocument();
      // The exit, $21, is as it traded that day: 21 Feb's bar runs from $19 to $23.
      expect(Number(screen.getByTestId("exit-level").getAttribute("y1"))).toBeCloseTo(yOf(21, 3, 23, 19), 6);
      expect(screen.queryByText(/Synthetic Test Record/)).not.toBeInTheDocument();
    });

    it("keeps both price lines without a record of splits when the prices show no adjustment between them", async () => {
      await open(BOUGHT_SOLD, served(RAW, 0.5), null, TRADE);
      expect(await screen.findByTestId("campaign-basis-unknown")).toHaveTextContent(NO_SPLIT_RECORD);
      expect(Number(screen.getByTestId("entry-level").getAttribute("y1"))).toBeCloseTo(yOf(40, 1, 43, 39), 6);
      expect(Number(screen.getByTestId("exit-level").getAttribute("y1"))).toBeCloseTo(yOf(50, 3, 52, 48), 6);
    });
  });
});

describe("the readout and the campaign box (#1547)", () => {
  const order = (date: string, quantity: number, price: number) => ({
    symbolValue: "NVDA", time: day(date), status: "filled", direction: quantity > 0 ? "buy" : "sell",
    fillQuantity: quantity, fillPrice: price, quantity,
  });
  const AVERAGE_LINE = "The blue dashed line is the average price of every buy up to each day.";
  const CLOSED: ClosedTradeItem = {
    ...OPEN_LOT, entry_time: "2024-02-13T15:00:00Z", entry_price: 50, quantity: 20, exit_time: "2024-02-21T15:00:00Z",
    exit_price: 70, current_price: null, profit_loss: 400, return_pct: 0.4, status: "CLOSED",
  };
  const open = async (orders: unknown[], trade: ClosedTradeItem, candles = CANDLES) => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: orders.length });
    mockFetchTickerCandles.mockResolvedValue({ ticker: "NVDA", source: "daily_prices", candles });
    runHolds(trade.exit_time ? [] : [trade]);
    renderModal(trade);
    await waitFor(() => expect(screen.getByText(new RegExp(`${candles.length} bars`))).toBeInTheDocument());
    if (orders.length > 0) await screen.findByTestId("campaign-details");
    await waitFor(() => expect(readout()).toBeInTheDocument());
  };
  const readout = () => screen.getByText(/^(Campaign |Trade )?(gain|loss):$/i).parentElement!;
  const hover = (i: number) => fireEvent.mouseEnter(document.querySelectorAll("svg g.cursor-pointer")[i]!);
  /** The badge drawn over the chart at the pointer. */
  const badge = () => [...document.querySelectorAll("svg text")].find((text) => /(gain|loss): /i.test(text.textContent ?? ""))!;

  // Buy 40 at $50, sell 30 at $70, buy 20 at $60, last close $90.
  const BOUGHT_SOLD_BOUGHT = [order("2024-02-06", 40, 50), order("2024-02-13", -30, 70), order("2024-02-21", 20, 60)];
  const SECOND_BUY: ClosedTradeItem = { ...OPEN_LOT, entry_time: "2024-02-21T15:00:00Z" };

  it("shows the campaign's gain and the shares held, with no price, after a sale and a second buy", async () => {
    await open(BOUGHT_SOLD_BOUGHT, SECOND_BUY);
    hover(3);
    // 21 Feb closes at $58: 2,100 + 30 x 58 - 3,200 = $640, 20%.
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$640\.00\(\+20\.0%\)· 30 shares held$/);
    expect(badge()).toHaveTextContent(/^Campaign gain: \+\$640\.00 \(\+20\.0%\)$/);
  });

  it("lists what was paid, what the sells brought in and what is held, which make the header's gain", async () => {
    await open(BOUGHT_SOLD_BOUGHT, SECOND_BUY);
    const campaign = screen.getByTestId("campaign-details");
    const tiles = [...campaign.querySelectorAll(".grid > div")].map((tile) => [...tile.children].map((line) => line.textContent));
    expect(tiles).toEqual([
      ["Average buy price", "$53.33", "every buy, sold shares included"],
      ["Last close", "$90.00", "close on the run's last session; still open"],
      ["Shares", "60 in / 30 out", "30 left · $3,200.00 paid"],
      ["Campaign window", "6 Feb 2024 → open", "every fill of the ticker"],
      ["Sold for", "$2,100.00", "all sells so far"],
      ["Held, at the last close", "$2,700.00", "not a stop — test ended"],
    ]);
    // 2,100 + 2,700 - 3,200 = $1,600, 50%.
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+50\.0%\)$/);
    // Amounts, not gains: neither is coloured as one.
    for (const id of ["campaign-sold-for", "campaign-held"]) {
      expect(within(campaign).getByTestId(id)).toHaveClass("text-ink");
      expect(within(campaign).getByTestId(id)).not.toHaveClass("text-accent");
    }
    expect(screen.getByRole("dialog").textContent).not.toMatch(/avg cost|average cost|realized/i);
    expect(screen.getByText(AVERAGE_LINE)).toBeInTheDocument();
  });

  it.each([
    // Paid 60 x 50 = $3,000. Sold at $70 for $4,200: +$1,200, 40%; at $40 for $2,400: -$600, 20%.
    ["gain", 70, 400, /^Campaign gain:\+\$1,200\.00\(\+40\.0%\)· no shares held$/, "$4,200.00"],
    ["loss", 40, -200, /^Campaign loss:−\$600\.00\(−20\.0%\)· no shares held$/, "$2,400.00"],
  ])("keeps the campaign's %s on every bar after all shares are sold", async (_word, price, tradeGain, words, soldFor) => {
    const orders = [order("2024-02-06", 40, 50), order("2024-02-13", 20, 50), order("2024-02-21", -60, price)];
    await open(orders, { ...CLOSED, exit_price: price, profit_loss: tradeGain, return_pct: tradeGain / 1000, is_win: tradeGain > 0 });
    // The closing bar, the bar after it, and the latest bar once the pointer has left the chart.
    hover(3);
    expect(readout()).toHaveTextContent(words);
    hover(4);
    expect(readout()).toHaveTextContent(words);
    fireEvent.mouseLeave(document.querySelector("svg g.cursor-pointer")!.closest("svg")!);
    expect(readout()).toHaveTextContent(words);
    // The line still ends on the closing bar: 6, 13 and 21 Feb.
    expect(gainLine()!.getAttribute("points")!.split(" ")).toHaveLength(3);
    expect(screen.getByTestId("campaign-sold-for").textContent).toBe(soldFor);
    expect(screen.getByTestId("campaign-held").textContent).toBe("$0.00");
    expect(screen.getByTestId("campaign-held").nextElementSibling!.textContent).toBe("no shares held");
  });

  it("keeps the gain of the last sale on a flat bar between two entries of one campaign", async () => {
    const orders = [order("2024-02-06", 40, 50), order("2024-02-13", -40, 70), order("2024-02-28", 20, 60)];
    await open(orders, { ...OPEN_LOT, entry_time: "2024-02-28T15:00:00Z" });
    hover(3);
    // 2,800 - 2,000 = $800, 40%.
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$800\.00\(\+40\.0%\)· no shares held$/);
    hover(4);
    // The run's last session, at its recorded close: 2,800 + 20 x 90 - 3,200 = $1,400, 43.8%.
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$1,400\.00\(\+43\.8%\)· 20 shares held$/);
    // Average $50 on 6, 13 and 21 Feb, then $53.33: level across the bar with no shares, never sloping over it.
    const points = gainLine()!.getAttribute("points")!.split(" ").map((point) => point.split(",").map(Number));
    expect(points).toHaveLength(4);
    expect(points[2]![1]).toBe(points[0]![1]);
    expect(points[3]![1]).toBeLessThan(points[2]![1]!);
  });

  it("names the opened trade's own gain when there are no campaign fills, and draws no average line", async () => {
    await open([], CLOSED);
    hover(2);
    // 20 x (57 - 50) = $140, 14%.
    expect(readout()).toHaveTextContent(/^Trade gain:\+\$140\.00\(\+14\.0%\)· 20 shares at \$50\.00$/);
    expect(badge()).toHaveTextContent(/^Trade gain: \+\$140\.00 \(\+14\.0%\)$/);
    hover(4);
    expect(readout()).toHaveTextContent(/^Trade gain:\+\$400\.00\(\+40\.0%\)· no shares held$/);
    expect(screen.queryByText(AVERAGE_LINE)).not.toBeInTheDocument();
  });

  it("doesn't say an open lot without campaign fills holds no shares, however long ago it was bought", async () => {
    // Bought on 5 Jan; the run ends on 28 Feb, at a recorded close of $90: 20 x (90 - 60) = $600, 50%.
    await open([], { ...OPEN_LOT, entry_time: "2024-01-05T15:00:00Z" });
    expect(readout()).toHaveTextContent(/^Trade gain:\+\$600\.00\(\+50\.0%\)· 20 shares at \$60\.00$/);
  });

  it("widens the badge to its text", async () => {
    await open([], { ...OPEN_LOT, quantity: 2000 });
    hover(4);
    expect(badge()).toHaveTextContent(/^Trade gain: \+\$60,000\.00 \(\+50\.0%\)$/);
    // 32 characters at 6.1 are 195.2, and 8 on each side.
    expect(badge().parentElement!.querySelector("rect")).toHaveAttribute("width", "212");
  });

  it("doesn't name the average line of a campaign held for one bar, which draws none", async () => {
    await open([order("2024-02-28", 20, 60)], { ...OPEN_LOT, entry_time: "2024-02-28T15:00:00Z" });
    expect(readout()).toHaveTextContent(/^Campaign gain:/);
    expect(screen.queryByText(AVERAGE_LINE)).not.toBeInTheDocument();
  });
});

describe("a run with more order events than one answer holds (#1569)", () => {
  const CUT_SHORT = "This window can't read all of this run's orders for NVDA, so this box doesn't show the campaign's share counts, average buy price, sales, gains or total.";
  // The trade opened: 20 shares bought at 60 on 13 Feb and sold at 65 on 14 Feb.
  const CLOSED_TRADE: ClosedTradeItem = {
    ...OPEN_LOT, exit_time: "2024-02-14T15:00:00Z", exit_price: 65, current_price: null, current_price_session: null,
    current_price_on_last_session: null, profit_loss: 100, return_pct: 0.0833, status: "CLOSED",
  };
  const cutShort = (orders: unknown[]) =>
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: orders.length, truncated: true, total: 2500 });

  it("shows the campaign of a ticker that trades only after the run's first 2,000 events", async () => {
    const others = Array.from({ length: 2000 }, () => ({ ...ORDERS[0], symbolValue: "AMD", time: day("2024-01-10") }));
    // As the server answers: the ticker is picked first, then the limit is applied.
    mockFetchRunOrders.mockImplementation(async (_run: string, limit: number, options?: { symbol?: string }) => {
      const matched = [...others, ...ORDERS].filter((o) => !options?.symbol || o.symbolValue === options.symbol);
      return { run_id: "run-abc", orders: matched.slice(0, limit), count: Math.min(matched.length, limit), truncated: matched.length > limit };
    });
    // The trade writes the ticker in another letter case than the events do.
    renderModal({ ...OPEN_LOT, symbol: "nvda" });

    const campaign = await screen.findByTestId("campaign-details");
    expect(mockFetchRunOrders.mock.calls).toEqual([["run-abc", 2000, { symbol: "NVDA" }]]);
    // 40 + 20 bought, 30 sold; paid 40×50 + 20×60 = 3,200.
    await waitFor(() => expect(campaign).toHaveTextContent("60 in / 30 out"));
    expect(campaign).toHaveTextContent("30 left · $3,200.00 paid");
    expect(screen.queryByTestId("campaign-orders-cut-short")).not.toBeInTheDocument();
  });

  it("shows nothing worked out from part of a closed trade's orders", async () => {
    cutShort(ORDERS);
    runHolds([]);
    renderModal(CLOSED_TRADE);
    expect(await screen.findByTestId("campaign-orders-cut-short")).toHaveTextContent(new RegExp(`^${CUT_SHORT.replace(/\./g, "\\.")}$`));
    await waitFor(() => expect(screen.getByText(/5 bars/)).toBeInTheDocument());
    await waitFor(() => expect(mockFetchRunClosedTrades).toHaveBeenCalled());

    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    const box = screen.getByTestId("campaign-details");
    const cell = (label: string) => within(box).getByText(label).parentElement;
    expect(cell("Average buy price")).toHaveTextContent(/^Average buy price—every buy/);
    expect(cell("Last sell")).toHaveTextContent(/^Last sell——$/);
    expect(cell("Shares")).toHaveTextContent(/^Shares— in \/ — out— left · — paid$/);
    expect(cell("Campaign window")).toHaveTextContent(/^Campaign window6 Feb 2024 → —every fill/);
    expect(cell("Sold for")).toHaveTextContent(/^Sold for—all sells/);
    expect(cell("Held, at the last close")).toHaveTextContent(/^Held, at the last close—not priced$/);

    // The fills read are listed as they happened, with no running count and no totals.
    const [, ...rows] = within(screen.getByTestId("campaign-fills")).getAllByRole("row");
    expect(rows).toHaveLength(4);
    for (const row of rows.slice(0, 3)) expect(within(row).getAllByRole("cell")[5]).toHaveTextContent(/^—$/);
    expect(rows[3]).toHaveTextContent(/^Bought — · sold —Net —$/);

    // No gain by bar, average line or campaign readout, and the chart ends by the trade's own exit:
    // 25 days before the first fill to 15 after 14 Feb, not after the last fill read (21 Feb).
    expect(gainLine()).toBeNull();
    fireEvent.mouseEnter(document.querySelectorAll("svg g.cursor-pointer")[3]!);
    expect(screen.getByTestId("hover-gain-unknown")).toHaveTextContent(/^—$/);
    expect(mockFetchTickerCandles).toHaveBeenLastCalledWith("NVDA", "2024-01-12", "2024-02-29");

    // The opened trade keeps its own figures.
    expect(screen.getByTestId("trade-profit-loss")).toHaveTextContent(/^\+\$100\.00$/);
  });

  it("keeps an open lot's campaign open when the orders read end with every share sold", async () => {
    cutShort([ORDERS[0], { ...ORDERS[2], fillQuantity: -40, quantity: -40 }]);
    renderModal(OPEN_LOT);
    await screen.findByTestId("campaign-orders-cut-short");
    const box = screen.getByTestId("campaign-details");
    expect(within(box).getByText("Campaign window").parentElement).toHaveTextContent(/6 Feb 2024 → open/);
    expect(within(box).getByText("Last close").parentElement).toHaveTextContent(/^Last close\$90\.00close on the run's last session; still open$/);
    expect(box).not.toHaveTextContent("no shares held");
    expect(screen.getByTestId("campaign-fills")).not.toHaveTextContent("flat");
  });

  it("says so when none of the orders read is a fill", async () => {
    cutShort([{ ...ORDERS[0], status: "submitted" }]);
    renderModal(OPEN_LOT);
    expect(await screen.findByTestId("campaign-orders-cut-short")).toHaveTextContent(CUT_SHORT);
    expect(screen.getByTestId("campaign-details")).toHaveTextContent("— in / — out");
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
  });
});

describe("shares still held at the end of the run (#1593)", () => {
  // The run ended on 28 Feb and recorded a close of $90; the chart runs on to 1 Mar, at $200.
  const AFTER_RUN = { ...CANDLES[4]!, date: "2024-03-01", high: 205, close: 200, closeunadj: 200 };
  const CLOSED_TRADE: ClosedTradeItem = {
    ...OPEN_LOT, id: "closed", entry_time: "2024-02-06T15:00:00Z", entry_price: 50, quantity: 30, exit_time: "2024-02-21T15:00:00Z", exit_price: 70,
    current_price: null, current_price_session: null, current_price_on_last_session: null, profit_loss: 600, return_pct: 0.4, status: "CLOSED",
  };
  const open = async (trade: ClosedTradeItem, runLastSession: string | null = "2024-02-28") => {
    mockFetchTickerCandles.mockResolvedValue({ ticker: "NVDA", source: "daily_prices", candles: [...CANDLES, AFTER_RUN] });
    renderModal(trade, undefined, runLastSession);
    await waitFor(() => expect(screen.getByText(/6 bars/)).toBeInTheDocument());
    await waitFor(() => expect(mockFetchRunClosedTrades).toHaveBeenCalled());
  };
  const hover = (i: number) => fireEvent.mouseEnter(document.querySelectorAll("svg g.cursor-pointer")[i]!);
  const readout = () => screen.getByText(/^(Campaign|Trade) (gain|loss):$/).parentElement!;
  const expectNoGain = () => {
    expect(screen.queryByText(/(gain|loss):/i)).not.toBeInTheDocument();
    expect(screen.queryByTestId("hover-gain-unknown")).not.toBeInTheDocument();
    expect(screen.queryByText("Pre-entry base setup candle")).not.toBeInTheDocument();
  };

  it.each([["its closed trade", CLOSED_TRADE], ["its open lot", OPEN_LOT]])("gives the campaign one gain, price and date, opened from %s", async (_row, trade) => {
    await open(trade);
    // 2,100 sold + 30 x 90 held - 3,200 paid = $1,600, 50%.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+50\.0%\)$/));
    const box = screen.getByTestId("campaign-details");
    expect(within(box).getByText("Last close").parentElement).toHaveTextContent(/^Last close\$90\.00close on the run's last session; still open$/);
    expect(screen.getByTestId("campaign-held")).toHaveTextContent(/^\$2,700\.00$/);
    // The run's last session agrees with the header; a bar inside the run keeps its own close:
    // 21 Feb at $58 is 2,100 + 30 x 58 - 3,200 = $640, 20%.
    hover(4);
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$1,600\.00\(\+50\.0%\)· 30 shares held$/);
    hover(3);
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$640\.00\(\+20\.0%\)· 30 shares held$/);
  });

  it.each([["a closed trade", CLOSED_TRADE], ["an open lot", OPEN_LOT]])("shows no gain on a bar after the run's last session, opened from %s", async (_row, trade) => {
    await open(trade);
    await waitFor(() => expect(gainLine()).not.toBeNull());
    // The latest bar, before the pointer is on the chart, and the same bar under it.
    expect(screen.getByText("1 Mar 2024", { selector: "span" })).toBeInTheDocument();
    expectNoGain();
    hover(5);
    expectNoGain();
    // The line ends on the run's last session: 6, 13, 21 and 28 Feb.
    expect(gainLine()!.getAttribute("points")!.split(" ")).toHaveLength(4);
  });

  it("dates the close, from a closed trade too, when it is older than the run's last session", async () => {
    runHolds([{ ...OPEN_LOT, current_price_session: "2024-02-21", current_price_on_last_session: false }]);
    await open(CLOSED_TRADE);
    await waitFor(() => expect(screen.getByTestId("campaign-last-close-note")).toHaveTextContent(/^close on 21 Feb 2024, the last the run recorded; still open$/));
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+50\.0%\)$/);
    // 28 Feb is still in the run, by its report: that bar keeps its own $120: 2,100 + 3,600 - 3,200.
    hover(4);
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$2,500\.00/);
    hover(5);
    expectNoGain();
  });

  it("shows an unknown gain, from a closed trade too, when a lot still held has no recorded close", async () => {
    runHolds([UNKNOWN_SIBLING]);
    await open(CLOSED_TRADE);
    await waitFor(() => expect(screen.getByTestId("campaign-not-priced").textContent).toBe(NOT_EVERY_LOT));
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    expect(screen.getByTestId("campaign-held")).toHaveTextContent(/^—$/);
    expect(within(screen.getByTestId("campaign-details")).getByText("Last close").parentElement).toHaveTextContent(/^Last close—still open$/);
    expect(gainLine()).toBeNull();
    hover(4);
    expect(screen.getByTestId("hover-gain-unknown")).toHaveTextContent(/^—$/);
    hover(5);
    expectNoGain();
    // The opened trade is the run's own record and stays.
    expect(screen.getByTestId("trade-profit-loss")).toHaveTextContent(/^\+\$600\.00$/);
  });

  it("shows an unknown gain when the run lists no open lot for shares its orders leave held", async () => {
    runHolds([]);
    await open(CLOSED_TRADE);
    await waitFor(() => expect(screen.getByTestId("campaign-average-buy-price")).toHaveTextContent(/^\$53\.33$/));
    expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign —$/);
    // No lot is listed, so the box doesn't say one can't be priced.
    expect(screen.queryByTestId("campaign-not-priced")).not.toBeInTheDocument();
    hover(4);
    expect(screen.getByTestId("hover-gain-unknown")).toHaveTextContent(/^—$/);
  });

  it("shows a sold campaign's gain up to the run's last session, and none after it", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [ORDERS[0], { ...ORDERS[2], fillQuantity: -40, quantity: -40 }], count: 2 });
    runHolds([]);
    await open(CLOSED_TRADE);
    // 40 x (70 - 50) = $800, 40%.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$800\.00 \(\+40\.0%\)$/));
    hover(4);
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$800\.00\(\+40\.0%\)· no shares held$/);
    hover(5);
    expectNoGain();
  });

  it("stops at the last day the run is known to cover when nothing names its last session", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [ORDERS[0], { ...ORDERS[2], fillQuantity: -40, quantity: -40 }], count: 2 });
    runHolds([]);
    await open(CLOSED_TRADE, null);
    await waitFor(() => expect(gainLine()).not.toBeNull());
    hover(3);
    expect(readout()).toHaveTextContent(/^Campaign gain:\+\$800\.00/);
    hover(4);
    expectNoGain();
  });

  it("ends an open lot without campaign fills at the run's last session, at its recorded close", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [], count: 0 });
    await open(OPEN_LOT);
    await waitFor(() => {
      hover(4);
      // 20 x (90 - 60) = $600, as the header says.
      expect(readout()).toHaveTextContent(/^Trade gain:\+\$600\.00\(\+50\.0%\)· 20 shares at \$60\.00$/);
    });
    hover(5);
    expectNoGain();
  });
});

describe("the chart reaches the run's last session while shares are held (#1603)", () => {
  const LAST_SESSION = "2024-06-28";
  // Bought on 6 and 13 Feb, part sold on 21 Feb: the last fill + 15 days is 7 Mar.
  const EARLIEST_LOT: ClosedTradeItem = { ...OPEN_LOT, id: "earliest", entry_time: "2024-02-06T15:00:00Z", entry_price: 50, quantity: 10, current_price_session: LAST_SESSION };
  const CLOSED_TRADE: ClosedTradeItem = {
    ...OPEN_LOT, id: "closed", entry_time: "2024-02-06T15:00:00Z", entry_price: 50, quantity: 30, exit_time: "2024-02-21T15:00:00Z", exit_price: 70,
    current_price: null, current_price_session: null, current_price_on_last_session: null, profit_loss: 600, return_pct: 0.4, status: "CLOSED",
  };
  const LAST_BAR = { ...CANDLES[4]!, date: LAST_SESSION, close: 90, closeunadj: 90 };
  const askedTo = () => mockFetchTickerCandles.mock.calls.map(([, , end]) => end as string);

  beforeEach(() => {
    runHolds([EARLIEST_LOT, { ...OPEN_LOT, current_price_session: LAST_SESSION }]);
    // As the server does: only the bars inside the dates asked for.
    mockFetchTickerCandles.mockImplementation(async (_ticker: string, start: string, end: string) => ({
      ticker: "NVDA", source: "daily_prices", candles: [...CANDLES, LAST_BAR].filter((bar) => bar.date >= start && bar.date <= end),
    }));
  });

  it.each([["its earliest open lot", EARLIEST_LOT], ["its closed trade", CLOSED_TRADE]])("draws the last session's bar with the header's gain, opened from %s", async (_row, trade) => {
    renderModal(trade, undefined, LAST_SESSION);
    await waitFor(() => expect(screen.getByText(/6 bars/)).toBeInTheDocument());
    expect(askedTo().at(-1)).toBe(LAST_SESSION);
    // 2,100 sold + 30 x 90 held - 3,200 paid = $1,600, 50%.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00 \(\+50\.0%\)$/));
    fireEvent.mouseEnter(document.querySelectorAll("svg g.cursor-pointer")[5]!);
    expect(screen.getByText("Campaign gain:").parentElement).toHaveTextContent(/^Campaign gain:\+\$1,600\.00\(\+50\.0%\)· 30 shares held$/);
  });

  it("keeps the window of a campaign that was closed", async () => {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders: [ORDERS[0], { ...ORDERS[2], fillQuantity: -40, quantity: -40 }], count: 2 });
    runHolds([]);
    renderModal(CLOSED_TRADE, undefined, LAST_SESSION);
    // 40 x (70 - 50) = $800: the orders, lots and splits are all read.
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$800\.00/));
    expect(new Set(askedTo())).toEqual(new Set(["2024-03-07"]));
  });

  it("reaches the last session from a closed trade whose orders were cut short, while the run lists an open lot", async () => {
    // The orders read end with every share sold; only the run's list says shares are held.
    const orders = [ORDERS[0], { ...ORDERS[2], fillQuantity: -40, quantity: -40 }];
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: 2, truncated: true, total: 2500 });
    renderModal(CLOSED_TRADE, undefined, LAST_SESSION);
    await screen.findByTestId("campaign-orders-cut-short");
    await waitFor(() => expect(screen.getByText(/6 bars/)).toBeInTheDocument());
    // Without the lot, 21 Feb + 15 days is 7 Mar.
    expect(askedTo().at(-1)).toBe(LAST_SESSION);
  });

  it("keeps the later end when the run's last session is inside the window", async () => {
    runHolds([OPEN_LOT]);
    renderModal(OPEN_LOT);
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00/));
    // 13 Feb + 20 days is 4 Mar, + 15 days is 19 Mar.
    expect(new Set(askedTo())).toEqual(new Set(["2024-03-19"]));
  });

  it("keeps the window when the run's last session isn't known", async () => {
    const lot = { ...EARLIEST_LOT, current_price_session: "2024-06-27", current_price_on_last_session: false };
    runHolds([lot]);
    renderModal(lot, undefined, null);
    await waitFor(() => expect(screen.getByTestId("campaign-total")).toHaveTextContent(/^Whole campaign \+\$1,600\.00/));
    // 6 Feb + 20 days is 26 Feb, + 15 days is 12 Mar.
    expect(new Set(askedTo())).toEqual(new Set(["2024-03-12"]));
  });
});

describe("which trade the window explains (#1559)", () => {
  const fill = (date: string, shares: number, more: object = {}) => ({
    symbolValue: "NVDA", time: day(date), status: "filled", fillQuantity: shares, fillPrice: 50, quantity: shares, ...more,
  });
  const NO_TRADE = "This run opened no trade in NVDA on 7 February 2024.";

  /** The run's record holds one trade in NVDA for each of these entry sessions, still open. */
  function runExplains(...entrySessions: string[]) {
    mockFetchRunFacts.mockImplementation(async (r: TradeFactsRequest) => {
      if (r.view !== "trade") return { run_id: r.run, view: r.view, rows: [], next_cursor: null, last_session: "2024-02-28" };
      if (!entrySessions.includes(r.entrySession)) throw new RunFactsRefusal("not_found", NO_TRADE);
      const trade = { ...foxaTrade, ticker: "NVDA", entry_session: r.entrySession, exit_session: null, open: true };
      return tradeFacts({ trade, rows: [openRow] });
    });
  }
  const asked = () =>
    mockFetchRunFacts.mock.calls.filter(([r]: [TradeFactsRequest]) => r.view === "trade").map(([r]: [TradeFactsRequest]) => [r.run, ...r.tickers, r.entrySession]);

  function openRowOf(entry: string, orders: unknown[] = ORDERS, more: object = {}) {
    mockFetchRunOrders.mockResolvedValue({ run_id: "run-abc", orders, count: orders.length, ...more });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TradeCandlestickModal
          trade={{ ...OPEN_LOT, entry_time: `${entry}T15:00:00Z` }}
          runId="run-abc"
          runLastSession="2024-02-28"
          v3
          onClose={() => {}}
        />
      </QueryClientProvider>,
    );
  }

  it("explains a lot added later by the trade it was added to", async () => {
    runExplains("2024-02-06");
    openRowOf("2024-02-13");
    expect(
      await screen.findByText("This lot was bought on 13 Feb 2024, in a trade that opened on 6 Feb 2024. The whole trade is explained here."),
    ).toBeInTheDocument();
    expect(asked()).toEqual([["run-abc", "NVDA", "2024-02-06"]]);
  });

  it("explains a second trade in the ticker by its own first buy", async () => {
    runExplains("2024-02-06", "2024-02-21");
    openRowOf("2024-02-21", [fill("2024-02-06", 40), fill("2024-02-13", -40), fill("2024-02-21", 20)]);
    expect(await screen.findByText("21 Feb 2024, still open")).toBeInTheDocument();
    expect(asked()).toEqual([["run-abc", "NVDA", "2024-02-21"]]);
  });

  it("tells a lot sold from one bought again in the same session by when each was bought", async () => {
    runExplains("2024-02-06", "2024-02-13");
    const hour = 3600;
    // 40 bought on 6 Feb; on 13 Feb 10 added at 15:00, all 50 sold at 16:00, and 20 bought at 17:00.
    const base = Date.parse("2024-02-13T15:00:00Z") / 1000;
    const orders = [
      fill("2024-02-06", 40),
      fill("2024-02-13", 10, { time: base }),
      fill("2024-02-13", -50, { time: base + hour }),
      fill("2024-02-13", 20, { time: base + 2 * hour }),
    ];
    openRowOf("2024-02-13", orders);
    expect(await screen.findByText(/in a trade that opened on 6 Feb 2024/)).toBeInTheDocument();
    expect(asked()).toEqual([["run-abc", "NVDA", "2024-02-06"]]);
  });

  it("says it can't tell when the row's time is none of that day's buys, in two trades", async () => {
    runExplains("2024-02-06", "2024-02-13");
    openRowOf("2024-02-13", [
      fill("2024-02-06", 40),
      ...[10, -50, 20].map((shares, i) => fill("2024-02-13", shares, { time: Date.parse(`2024-02-13T${16 + i}:00:00Z`) / 1000 })),
    ]);
    expect(
      await screen.findByText("This run bought NVDA in more than one trade on 13 Feb 2024, so this window can't tell which trade this row belongs to."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("trade-explanation")).not.toBeInTheDocument();
  });

  it("explains an opening order filled over two sessions by its first fill, from either day's row", async () => {
    runExplains("2024-02-06");
    openRowOf("2024-02-07", [fill("2024-02-06", 25, { orderId: 1, status: "partiallyFilled" }), fill("2024-02-07", 15, { orderId: 1 })]);
    expect(await screen.findByText("6 Feb 2024, still open")).toBeInTheDocument();
    expect(screen.queryByText(NO_TRADE)).not.toBeInTheDocument();
    expect(asked()).toEqual([["run-abc", "NVDA", "2024-02-06"]]);
  });

  it("an opening order filled over two sessions, and kept only with its last fill's time, isn't read as no trade", async () => {
    runExplains("2024-02-06");
    // The stored order: placed and first filled on 6 Feb, dated by its last fill on 7 Feb.
    openRowOf("2024-02-07", [
      { symbol: { value: "NVDA" }, status: 3, time: "2024-02-06T14:31:00Z", lastFillTime: "2024-02-07T14:31:00Z", quantity: 40, price: 50 },
    ]);
    expect(
      await screen.findByText("This run's orders hold no first buy for this row, so this window can't tell which trade it belongs to."),
    ).toBeInTheDocument();
    expect(screen.queryByText(NO_TRADE)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "NVDA, session by session" })).toHaveAttribute("aria-expanded", "true");
  });

  it("doesn't guess when the ticker's orders were cut short, and still shows the list", async () => {
    runExplains("2024-02-06");
    openRowOf("2024-02-13", ORDERS, { truncated: true });
    expect(
      await screen.findByText("This window can't read all of this run's orders for NVDA, so it can't tell which trade this row belongs to."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("trade-explanation")).not.toBeInTheDocument();
    expect(await screen.findByText(/^The run's record holds no decisions for NVDA from /)).toBeInTheDocument();
  });

  it("doesn't guess for a lot added later when the run has no record of splits", async () => {
    runExplains("2024-02-06");
    runHolds([OPEN_LOT], null as never);
    openRowOf("2024-02-13");
    expect(
      await screen.findByText("This run has no record of splits, so this window can't tell which trade this row belongs to."),
    ).toBeInTheDocument();
  });

  it("asks again for orders that couldn't be loaded, then explains the trade", async () => {
    runExplains("2024-02-06");
    mockFetchRunOrders.mockRejectedValueOnce(new Error("network down"));
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TradeCandlestickModal trade={OPEN_LOT} runId="run-abc" runLastSession="2024-02-28" v3 onClose={() => {}} />
      </QueryClientProvider>,
    );
    const said = await screen.findByText("This run's orders and splits couldn't be loaded, so this window can't tell which trade this row belongs to.");
    fireEvent.click(within(said.parentElement!).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("6 Feb 2024, still open")).toBeInTheDocument();
  });
});
