import { fireEvent, render, screen } from "@testing-library/react";
import { V3TickerQuickLook } from "./V3TickerQuickLook";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("../workbench/StockIntrospectionPanel", () => ({
  StockIntrospectionPanel: ({ ticker, asOfDate }: { ticker: string; asOfDate: string }) => (
    <div data-testid="full-chart">{`${ticker} ${asOfDate}`}</div>
  ),
}));

const TICKERS = ["AAA", "BBB", "CCC"];

function renderQuickLook(ticker = "BBB") {
  const onStep = jest.fn();
  const onClose = jest.fn();
  render(
    <V3TickerQuickLook
      ticker={ticker}
      asOf="2026-12-04"
      tickers={TICKERS}
      row={{ ticker, rs_rating: 92, price_above_sma200d: true }}
      fields={["ticker", "rs_rating", "price_above_sma200d"]}
      chartOrigin={{ kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" }}
      onStep={onStep}
      onClose={onClose}
    />,
  );
  return { onStep, onClose };
}

describe("V3TickerQuickLook (issue #474)", () => {
  it("shows the full chart for the ticker on the results' date, and why it is in", () => {
    renderQuickLook();
    expect(screen.getByTestId("full-chart").textContent).toBe("BBB 2026-12-04");
    const why = screen.getByTestId("v3-quick-look-why");
    expect(why.textContent).toMatch(/In the query's results on 2026-12-04, row 2 of 3\./);
    expect(why.textContent).toMatch(/rs_rating92/);
    expect(why.textContent).not.toMatch(/ticker/);
  });

  it("opens the same chart in a new tab, carrying where it came from", () => {
    renderQuickLook();
    const link = screen.getByRole("link", { name: "Open in new tab" });
    expect(link.getAttribute("target")).toBe("_blank");
    expect(link.getAttribute("href")).toBe("/en/stock/BBB/chart?as_of=2026-12-04&from=strategy%3Ars-leaders%403f2a91c0b7aa");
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
});
