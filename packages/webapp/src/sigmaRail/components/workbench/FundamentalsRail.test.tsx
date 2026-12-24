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
