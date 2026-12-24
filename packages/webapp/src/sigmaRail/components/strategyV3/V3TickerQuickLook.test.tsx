import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";

import { fetchStockIntrospection } from "../../api/screens";
import { fetchStockLinks } from "../../api/stockSummary";
import { TickerLink } from "../TickerLink";
import { V3TickerQuickLook, closesUpTo, periodReturn } from "./V3TickerQuickLook";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../../api/screens", () => ({ ...jest.requireActual("../../api/screens"), fetchStockIntrospection: jest.fn() }));
jest.mock("../../api/stockSummary", () => ({ fetchStockLinks: jest.fn() }));
jest.mock("../workbench/BookmarkButton", () => ({ BookmarkButton: () => null }));

const overview = fetchStockIntrospection as jest.Mock;
const links = jest.mocked(fetchStockLinks);
const LISTING = { isdelisted: false, companysite: "https://bravo.example", secfilings: "https://www.sec.gov/bbb" };

/** 300 sessions rising by 1 a day to 2026-12-04, then two sessions after it. */
function series() {
  const out = [];
  const start = Date.UTC(2025, 9, 1);
  for (let i = 0; i < 300; i++) {
    const time = new Date(start + i * 86_400_000).toISOString().slice(0, 10);
    out.push({ time, open: 100 + i, high: 100 + i, low: 100 + i, close: 100 + i, volume: 1 });
  }
  out[out.length - 1]!.time = "2026-12-04";
  out.push({ time: "2026-12-05", open: 1, high: 1, low: 1, close: 1, volume: 1 });
  return out;
}

beforeEach(() => {
  overview.mockReset();
  links.mockReset();
  links.mockResolvedValue({ names: { exchange: "NYSE" }, listing: LISTING });
  overview.mockResolvedValue({
    ticker: "BBB",
    as_of: "2026-12-04",
    company_name: "Bravo Corp",
    sector: "Technology",
    industry: "Software",
    as_of_kpis: { close: 399, rs_rating: 92, mrt_roe: 0.21 },
    chart_series: series(),
  });
});

const TICKERS = ["AAA", "BBB", "CCC"];

function Providers({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
const renderWithClient = (ui: React.ReactElement) => render(ui, { wrapper: Providers });

function renderQuickLook(ticker = "BBB") {
  const onStep = jest.fn();
  const onClose = jest.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <V3TickerQuickLook
        ticker={ticker}
        asOf="2026-12-04"
        tickers={TICKERS}
        row={{ ticker, rs_rating: 92, price_above_sma200d: true }}
        fields={["ticker", "rs_rating", "price_above_sma200d"]}
        chartOrigin={{ kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" }}
        onStep={onStep}
        onClose={onClose}
      />
    </QueryClientProvider>
  );
  return { onStep, onClose };
}

describe("V3TickerQuickLook (issue #474)", () => {
  it("summarises the ticker on the results' date: why it is in, sparkline, returns, technicals and fundamentals", async () => {
    renderQuickLook();
    expect(await screen.findByText("Bravo Corp · Technology · Software")).toBeTruthy();
    expect(overview).toHaveBeenCalledWith("BBB", "2026-12-04", expect.any(Number), 0, false);
    expect(screen.getByTestId("v3-quick-look-sparkline")).toBeTruthy();
    const returns = screen.getByTestId("v3-quick-look-returns").textContent ?? "";
    // 399 now; 394 five sessions back. Sessions after the results' date are left out.
    expect(returns).toContain(`1 week+${((399 / 394 - 1) * 100).toFixed(1)}%`);
    expect(returns).toContain(`1 year+${((399 / 147 - 1) * 100).toFixed(1)}%`);
    expect(screen.getByText("RS").nextSibling?.textContent).toBe("92");
    expect(screen.getByText("ROE").nextSibling?.textContent).toBe("21.0%");
    // The full chart is the advanced chart, not part of this panel.
    expect(screen.queryByRole("heading", { name: "Yearly earnings" })).toBeNull();
    const why = screen.getByTestId("v3-quick-look-why");
    expect(why.textContent).toMatch(/In the query's results on 2026-12-04, row 2 of 3\./);
    expect(why.textContent).toMatch(/rs_rating92/);
    expect(why.textContent).not.toMatch(/ticker/);
  });

  it("opens the advanced chart in a new tab, carrying where it came from", () => {
    renderQuickLook();
    const link = screen.getByRole("link", { name: "Open advanced chart" });
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("href")).toBe(
      "/en/stock/BBB/chart?as_of=2026-12-04&from=strategy%3Ars-leaders%403f2a91c0b7aa"
    );
  });

  it("steps with Up and Down, and closes with Esc", () => {
    const { onStep, onClose } = renderQuickLook();
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(onStep).toHaveBeenLastCalledWith("CCC");
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(onStep).toHaveBeenLastCalledWith("AAA");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
  });

  it("stops at the ends of the list", () => {
    const { onStep } = renderQuickLook("AAA");
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(onStep).not.toHaveBeenCalled();
    expect((screen.getByRole("button", { name: "Previous ticker" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("leaves arrow keys alone while typing in a field", () => {
    const { onStep } = renderQuickLook();
    const input = document.createElement("input");
    document.body.appendChild(input);
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(onStep).not.toHaveBeenCalled();
    input.remove();
  });

  it("says plainly when the ticker isn't in the results", () => {
    const onStep = jest.fn();
    renderWithClient(
      <V3TickerQuickLook
        ticker="ZZZ"
        asOf="2026-12-04"
        tickers={TICKERS}
        row={null}
        fields={["ticker", "rs_rating"]}
        onStep={onStep}
        onClose={jest.fn()}
      />
    );
    expect(screen.getByTestId("v3-quick-look-why").textContent).toBe(
      "Why it is inNot in the query's results on 2026-12-04."
    );
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(onStep).not.toHaveBeenCalled();
  });

  it("is a dialog that takes focus, and gives it back on close", () => {
    const opener = document.createElement("button");
    document.body.appendChild(opener);
    opener.focus();
    const { unmount } = renderWithClient(
      <V3TickerQuickLook
        ticker="BBB"
        asOf="2026-12-04"
        tickers={TICKERS}
        row={null}
        fields={[]}
        onStep={jest.fn()}
        onClose={jest.fn()}
      />
    );
    const dialog = screen.getByRole("dialog", { name: "BBB quick look" });
    expect(document.activeElement).toBe(dialog);
    unmount();
    expect(document.activeElement).toBe(opener);
    opener.remove();
  });

  it("closes on a click outside only", () => {
    const { onClose } = renderQuickLook();
    fireEvent.mouseDown(screen.getByTestId("v3-quick-look"));
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.mouseDown(screen.getByTestId("v3-quick-look").parentElement!);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("stops listening for keys once closed", () => {
    const onStep = jest.fn();
    const { unmount } = renderWithClient(
      <V3TickerQuickLook
        ticker="BBB"
        asOf="2026-12-04"
        tickers={TICKERS}
        row={null}
        fields={[]}
        onStep={onStep}
        onClose={jest.fn()}
      />
    );
    unmount();
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(onStep).not.toHaveBeenCalled();
  });

  it("says when the last close is before the results' date, and formats values like the table", async () => {
    overview.mockResolvedValue({
      ticker: "BBB",
      as_of: "2026-11-20",
      as_of_kpis: {},
      chart_series: [{ time: "2026-11-20", open: 1, high: 1, low: 1, close: 1, volume: 1 }],
    });
    renderQuickLook();
    expect(await screen.findByText(/Price to 2026-12-04 \(last close 2026-11-20\)/)).toBeTruthy();
    expect(screen.getByTestId("v3-quick-look-why").textContent).toMatch(/price_above_sma200dyes/);
  });

  it("dates the last close by the last day that has one (#1102)", async () => {
    const unpriced = { open: null, high: null, low: null, close: null, volume: null };
    overview.mockResolvedValue({
      ticker: "BBB",
      as_of: "2026-12-04",
      as_of_kpis: {},
      chart_series: [
        { time: "2026-11-20", open: 1, high: 1, low: 1, close: 1, volume: 1 },
        { time: "2026-12-04", ...unpriced },
      ],
    });
    renderQuickLook();
    expect(await screen.findByText(/Price to 2026-12-04 \(last close 2026-11-20\)/)).toBeTruthy();
  });

  it("says when the summary can't load, with Try again", async () => {
    overview.mockRejectedValue(new Error("Server unavailable"));
    renderQuickLook();
    expect(await screen.findByTestId("v3-quick-look-error")).toHaveTextContent(/^Couldn't load BBB's summary\./);
    expect(screen.getByRole("button", { name: /Try again/ })).toBeTruthy();
  });
});

const outside = () => screen.getAllByRole("link", { name: /opens in a new tab/ }).map((link) => [link.textContent, link.getAttribute("href")]);
const MARKET_LINKS = [
  ["Yahoo Finance", "https://finance.yahoo.com/quote/BBB/"],
  ["TradingView", "https://www.tradingview.com/chart/?symbol=NYSE%3ABBB"],
  ["Finviz", "https://finviz.com/quote.ashx?t=BBB"],
  ["StockAnalysis", "https://stockanalysis.com/stocks/bbb/"],
];

describe("links to other sites (#1441)", () => {
  it("are the stock page's, under the company line, and today's rather than the results' date's", async () => {
    renderQuickLook();
    const row = await screen.findByRole("navigation", { name: "Links to other sites" });
    expect(outside()).toEqual([...MARKET_LINKS, ["Company website", "https://bravo.example"], ["SEC filings", "https://www.sec.gov/bbb"]]);
    expect((await screen.findByText("Bravo Corp · Technology · Software")).nextElementSibling).toBe(row);
    expect(links.mock.calls.map(([asked]) => asked)).toEqual([{ ticker: "BBB", asOfDate: null, signal: expect.any(AbortSignal) }]);
  });

  it("leave Up, Down and Esc to the quick look when one has the focus", async () => {
    const { onStep, onClose } = renderQuickLook();
    const link = await screen.findByRole("link", { name: "Finviz (opens in a new tab)" });
    link.focus();
    fireEvent.keyDown(link, { key: "ArrowDown" });
    fireEvent.keyDown(link, { key: "ArrowUp" });
    expect(onStep.mock.calls).toEqual([["CCC"], ["AAA"]]);
    fireEvent.keyDown(link, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("don't say a stock with no prices and no stored listing failed to load", async () => {
    links.mockResolvedValue({ names: null, listing: { isdelisted: null, companysite: null, secfilings: null } });
    renderQuickLook();
    const row = await screen.findByRole("navigation", { name: "Links to other sites" });
    expect(row.textContent).toBe("Yahoo FinanceTradingViewFinvizStockAnalysis");
  });

  it.each([
    ["the listing fails", () => links.mockResolvedValue({ names: { exchange: "NYSE" }, listing: null }), MARKET_LINKS],
    ["the whole request fails", () => links.mockRejectedValue(new Error("no")), MARKET_LINKS.map((link) => (link[0] === "TradingView" ? ["TradingView", "https://www.tradingview.com/chart/?symbol=BBB"] : link))],
  ])("keep the market sites when %s, and the rest of the quick look", async (_name, fail, expected) => {
    fail();
    renderQuickLook();
    expect(await screen.findByText("The company website and SEC filings links did not load.")).toBeTruthy();
    expect(outside()).toEqual(expected);
    expect(await screen.findByText("Bravo Corp · Technology · Software")).toBeTruthy();
  });
});

describe("quick look returns", () => {
  it("uses closes up to the date and needs enough history", () => {
    const closes = closesUpTo(
      [
        { time: "2026-12-03", open: 0, high: 0, low: 0, close: 10, volume: 0 },
        { time: "2026-12-01", open: 0, high: 0, low: 0, close: 8, volume: 0 },
        { time: "2026-12-05", open: 0, high: 0, low: 0, close: 99, volume: 0 },
      ],
      "2026-12-04"
    );
    expect(closes).toEqual([8, 10]);
    expect(periodReturn(closes, 1)).toBeCloseTo(25);
    expect(periodReturn(closes, 2)).toBeNull();
  });
});

// On a phone the panel fills the screen (CSS, which jsdom doesn't apply), so Close is the only way
// out there; it shows at every width, so these tests don't depend on one.
describe("closing on a phone (#586)", () => {
  function Opened() {
    const [open, setOpen] = useState<string | null>(null);
    return (
      <>
        <TickerLink ticker="BBB" onOpen={setOpen} data-testid="row-bbb" />
        {open ? (
          <V3TickerQuickLook
            ticker={open}
            asOf="2026-12-04"
            tickers={TICKERS}
            row={{ ticker: open }}
            fields={["ticker"]}
            onStep={setOpen}
            onClose={() => setOpen(null)}
          />
        ) : null}
      </>
    );
  }

  it("has a visible Close that closes it and gives focus back to the row it was opened from", () => {
    renderWithClient(<Opened />);
    // A tap: no focus beforehand, as on a touch screen.
    fireEvent.click(screen.getByTestId("row-bbb"));
    const dialog = screen.getByRole("dialog", { name: "BBB quick look" });
    expect(document.activeElement).toBe(dialog);
    const close = within(dialog).getByRole("button", { name: "Close quick look" });
    expect(close).toHaveTextContent("Close");
    fireEvent.click(close);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId("row-bbb"));
  });

  it("counts the same list in its header and in why it is in", () => {
    renderWithClient(<Opened />);
    fireEvent.click(screen.getByTestId("row-bbb"));
    const dialog = screen.getByRole("dialog", { name: "BBB quick look" });
    expect(dialog).toHaveTextContent("Row 2 of 3");
    expect(screen.getByTestId("v3-quick-look-why")).toHaveTextContent("row 2 of 3");
  });
});
