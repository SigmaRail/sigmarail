import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchBacktestSpecs } from "../api/backtests";
import { BacktestRunSetupDialog } from "./BacktestRunSetupDialog";

jest.mock("../api/backtests", () => ({ fetchBacktestSpecs: jest.fn(), submitBacktest: jest.fn() }));
jest.mock("../api/screens", () => ({ fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-04", "2026-12-03"]) }));
jest.mock("./workbench/EvaluationSettingsPanel", () => ({
  INITIAL_EVALUATION_CONFIG: { start_date: "", end_date: "" },
  EvaluationSettingsPanel: () => <div data-testid="evaluation-settings" />,
}));

// 150 characters, like the frozen copies' names, with an id that has no break opportunities.
const LONG_TITLE = `Minervini composite (v3 port) — frozen copy of signed hash deb672b4 ${"x".repeat(150)}`.slice(0, 150);
const IR_ID = "v3-swing-minervini-composite-deb672b4";

describe("BacktestRunSetupDialog (issue #443)", () => {
  it("keeps a 150-character strategy name inside the dialog, full name on hover", async () => {
    (fetchBacktestSpecs as jest.Mock).mockResolvedValue([{ ir_id: IR_ID, title: LONG_TITLE, schema_status: "v3" }]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <BacktestRunSetupDialog open onOpenChange={() => undefined} initialIrId={IR_ID} />
      </QueryClientProvider>,
    );
    expect(LONG_TITLE).toHaveLength(150);

    await waitFor(() => expect(screen.getByTestId("backtest-setup-strategy").textContent).toBe(`${LONG_TITLE} · ${IR_ID}`));
    const shown = screen.getByTestId("backtest-setup-strategy");
    // The name is cut with an ellipsis rather than widening anything.
    expect(shown.className).toMatch(/\btruncate\b/);
    expect(shown.className).toMatch(/\bmin-w-0\b/);
    const trigger = screen.getByRole("combobox", { name: "Strategy" });
    expect(trigger.getAttribute("title")).toBe(`${LONG_TITLE} · ${IR_ID}`);

    // The dialog's one grid track can shrink below its content, and so can its body.
    const dialog = screen.getByRole("dialog");
    expect(dialog.className).toContain("grid-cols-[minmax(0,1fr)]");
    expect(screen.getByTestId("backtest-setup-body").className).toMatch(/\bmin-w-0\b/);

    // Every cost field is present, full width in its cell, and can shrink.
    for (const label of ["Commission / share ($)", "Min commission / order ($)", "Slippage (bps)"]) {
      const input = screen.getByLabelText(label);
      expect(input.className).toMatch(/\bw-full\b/);
      expect(input.className).toMatch(/\bmin-w-0\b/);
    }
  });
});
