import { fireEvent, render, screen } from "@testing-library/react";
import type { StockIntrospectionData } from "../../types";
import { FundamentalsRail } from "./FundamentalsRail";

/** 41.2 of liabilities over 35 of equity is 1.177…, shown to two places. */
const data = { as_of_kpis: { mrq_de: 41.2 / 35 } } as unknown as StockIntrospectionData;

it("names the liabilities ratio for what it is, never as debt (#1353)", () => {
  render(<FundamentalsRail data={data} open onToggle={() => undefined} />);
  fireEvent.mouseDown(screen.getByRole("tab", { name: "Overview" }), { button: 0 });

  expect(screen.getByText("Liabilities to equity").parentElement).toHaveTextContent(/^Liabilities to equity1\.18$/);
  expect(screen.queryByText("D/E")).toBeNull();
});

describe.each([
  ["ROE", "mrt_roe"],
  ["ROIC", "mrt_roic"],
  ["Net mgn", "mrt_netmargin"],
  ["Gross mgn", "mrt_grossmargin"],
])("%s reads as the fraction it is served as, never guessed from its size (#1465)", (label, field) => {
  it.each([
    [0.21, "21.0%"],
    [1.6, "160.0%"],
    [1.8, "180.0%"],
    [-0.05, "−5.0%"],
    [-2.4, "−240.0%"],
    [0, "0.0%"],
    [null, "—"],
    [undefined, "—"],
  ])("%s reads %s", (value, text) => {
    const kpis = { as_of_kpis: { [field]: value } } as unknown as StockIntrospectionData;
    render(<FundamentalsRail data={kpis} open onToggle={() => undefined} />);
    fireEvent.mouseDown(screen.getByRole("tab", { name: "Overview" }), { button: 0 });

    expect(screen.getByText(label).parentElement!.textContent).toBe(`${label}${text}`);
  });
});
