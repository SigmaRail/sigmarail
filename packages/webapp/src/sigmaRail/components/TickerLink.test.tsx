import { fireEvent, render, screen } from "@testing-library/react";
import { TickerLink } from "./TickerLink";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));

const FROM = { kind: "strategy" as const, id: "rs-leaders", revision: "3f2a91c0b7aa" };

describe("TickerLink (issue #473)", () => {
  it("is a real link carrying the date and origin", () => {
    render(<TickerLink ticker="NVDA" asOf="2026-12-04" from={FROM} onOpen={jest.fn()} />);
    const link = screen.getByRole("link", { name: "NVDA" });
    expect(link.getAttribute("href")).toBe("/en/stock/NVDA/chart?as_of=2026-12-04&from=strategy%3Ars-leaders%403f2a91c0b7aa");
  });

  it("does what the view did before on a plain click", () => {
    const onOpen = jest.fn();
    const onRow = jest.fn();
    render(
      <div onClick={onRow}>
        <TickerLink ticker="NVDA" onOpen={onOpen} />
      </div>,
    );
    const click = new MouseEvent("click", { bubbles: true, cancelable: true, button: 0 });
    fireEvent(screen.getByRole("link"), click);
    expect(onOpen).toHaveBeenCalledWith("NVDA");
    expect(click.defaultPrevented).toBe(true);
    expect(onRow).not.toHaveBeenCalled();
  });

  it.each([
    ["command-click", { metaKey: true }],
    ["control-click", { ctrlKey: true }],
    ["shift-click", { shiftKey: true }],
    ["middle-click", { button: 1 }],
  ])("leaves a %s to the browser, which opens the address in a new tab", (_, init) => {
    const onOpen = jest.fn();
    render(<TickerLink ticker="NVDA" onOpen={onOpen} />);
    const click = new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, ...init });
    fireEvent(screen.getByRole("link"), click);
    expect(onOpen).not.toHaveBeenCalled();
    expect(click.defaultPrevented).toBe(false);
  });
});
