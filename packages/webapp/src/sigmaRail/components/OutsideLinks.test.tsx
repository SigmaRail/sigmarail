import { render, screen, within } from "@testing-library/react";

import { OutsideLinks } from "./OutsideLinks";

const LISTING = { isdelisted: false, companysite: "http://www.apple.com", secfilings: "https://www.sec.gov/aapl" };
const FAILED = "The company website and SEC filings links did not load.";

test("each link opens in a new tab and says so, in a row that has a name", () => {
  render(<OutsideLinks ticker="AAPL" exchange="NASDAQ" listing={{ status: "ready", data: LISTING }} />);
  const links = within(screen.getByRole("navigation", { name: "Links to other sites" })).getAllByRole("link");
  expect(links.map((link) => link.textContent)).toEqual(["Yahoo Finance", "TradingView", "Finviz", "StockAnalysis", "Company website", "SEC filings"]);
  expect(links[0]).toHaveAccessibleName("Yahoo Finance (opens in a new tab)");
  expect(links[5]).toHaveAccessibleName("SEC filings (opens in a new tab)");
  for (const link of links) {
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  }
});

test("when the listing fails, the market links stay and a sentence says what is missing", () => {
  render(<OutsideLinks ticker="AAPL" exchange="NASDAQ" listing={{ status: "failed", error: null }} />);
  expect(screen.getByRole("navigation").textContent).toBe(`Yahoo FinanceTradingViewFinvizStockAnalysis${FAILED}`);
});

test("while the listing loads there are no links, which a delisted stock would then lose", () => {
  render(<OutsideLinks ticker="AAPL" exchange="NASDAQ" listing={{ status: "loading" }} />);
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(screen.queryAllByRole("link")).toEqual([]);
});

test("a delisted stock with no stored address has no row", () => {
  const { container } = render(<OutsideLinks ticker="TWTR" exchange="NYSE" listing={{ status: "ready", data: { isdelisted: true, companysite: null, secfilings: null } }} />);
  expect(container).toBeEmptyDOMElement();
});
