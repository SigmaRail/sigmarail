import { render, screen } from "@testing-library/react";
import { DescribedText, V3ExprViewProvider, fallbackDescription } from "./V3ExprView";

describe("rules read as sentences (#671)", () => {
  it("shows each parameter's value beside its name, which stays as written", () => {
    render(
      <V3ExprViewProvider descriptions={{}} params={{ top_n: { type: "number", value: 5 }, exit_rs: { type: "number", value: 70 } }}>
        <p data-testid="s">
          <DescribedText text="when Relative strength rating (percentile 0-100) is below parameter exit_rs: target a weight of 0.95 / parameter top_n" />
        </p>
      </V3ExprViewProvider>,
    );
    expect(screen.getByTestId("s")).toHaveTextContent(
      "when Relative strength rating (percentile 0-100) is below parameter exit_rs (70): target a weight of 0.95 / parameter top_n (5)",
    );
    expect(screen.getAllByTestId("param-inline").map((e) => e.getAttribute("title"))).toEqual(["parameter exit_rs = 70", "parameter top_n = 5"]);
  });

  it("leaves a parameter the strategy doesn't have, and text with none, as it is", () => {
    render(<p data-testid="s"><DescribedText text="when parameter missing is true" params={{}} /></p>);
    expect(screen.getByTestId("s")).toHaveTextContent("when parameter missing is true");
    expect(screen.queryByTestId("param-inline")).toBeNull();
  });

  it("before the description arrives, a field reads by its served title, not its key", () => {
    const titles = { "row.closeunadj": "Close, unadjusted as traded (price)" };
    expect(fallbackDescription({ type: "ref", ns: "row", field: "closeunadj" }, titles)).toBe("Close, unadjusted as traded (price)");
    expect(fallbackDescription({ type: "ref", ns: "row", field: "volume" }, titles)).toBe("volume");
    expect(fallbackDescription({ type: "ref", ns: "param", field: "risk_pct" }, titles)).toBe("parameter risk_pct");
  });
});
