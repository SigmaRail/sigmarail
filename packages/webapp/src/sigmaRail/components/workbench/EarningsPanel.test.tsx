import { render, screen } from "@testing-library/react";
import { EarningsPanel } from "./EarningsPanel";

describe("the earnings panel writes figures by the shared rule (#1003 step 7)", () => {
  it("gives a fall a true minus, signs a rise, and groups sales digits", () => {
    render(
      <EarningsPanel
        quarterly={[]}
        annual={[
          { year: "2025", eps: -1.234, eps_chg_pct: -25.04, sales_m: 12345.6, sales_chg_pct: 8.25 },
        ]}
      />,
    );
    const row = screen.getAllByRole("row")[1]!;
    expect(row).toHaveTextContent("−1.23");
    expect(row).toHaveTextContent("−25.0%");
    expect(row).toHaveTextContent("12,346");
    expect(row).toHaveTextContent("+8.3%");
    expect(row).not.toHaveTextContent("-");
  });
});
