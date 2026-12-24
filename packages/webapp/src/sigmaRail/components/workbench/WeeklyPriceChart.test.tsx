import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { WeeklyPriceChart } from "./WeeklyPriceChart";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));

const bar = (time: string, close: number | null) => ({ time, open: close, high: close, low: close, close, volume: null });

it("measures a return from the last day with a stored close (#1102)", () => {
  // A week before 2026-12-04 is 2026-11-27, which has no close; the last one before it is 80.
  const candles = [bar("2026-11-26", 80), bar("2026-11-27", null), bar("2026-12-03", 100), bar("2026-12-04", null)];
  render(<MemoryRouter><WeeklyPriceChart ticker="ZZQ" asOfDate="2026-12-04" candles={candles} /></MemoryRouter>);
  expect(screen.getByText("1W").nextSibling!.textContent).toBe("+25.0%");
  // Two priced weeks, 80 then 100: the line starts at the bottom and ends at the top, never at 0.
  expect(screen.getByRole("img", { name: "ZZQ weekly closing prices" }).querySelector("polyline")!.getAttribute("points"))
    .toBe("0.0,170.0 1000.0,20.0");
});
