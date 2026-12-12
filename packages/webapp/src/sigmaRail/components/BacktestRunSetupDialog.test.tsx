import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { fetchBacktestSpecs, submitBacktest } from "../api/backtests";
import { BacktestRunSetupDialog } from "./BacktestRunSetupDialog";
import { LearnProvider, useLearn } from "../learn/LearnProvider";
import { learnContentFromSpec } from "../learn/specContent";

jest.mock("../api/backtests", () => ({ fetchBacktestSpecs: jest.fn(), submitBacktest: jest.fn() }));
jest.mock("../api/screens", () => ({ fetchAsOfRange: jest.fn().mockResolvedValue(["2026-12-04", "2026-12-03"]) }));
jest.mock("./workbench/EvaluationSettingsPanel", () => ({
  INITIAL_EVALUATION_CONFIG: { start_date: "", end_date: "" },
  EvaluationSettingsPanel: () => <div data-testid="evaluation-settings" />,
}));

// A 150-character name, like the frozen copies' names; the id itself has no spaces.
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

    await waitFor(() => expect(screen.getByTestId("backtest-setup-strategy").textContent).toBe(LONG_TITLE)); // no id in the words (#1004)
    const shown = screen.getByTestId("backtest-setup-strategy");
    // The name is cut with an ellipsis rather than widening anything.
    expect(shown.className).toMatch(/\btruncate\b/);
    expect(shown.className).toMatch(/\bmin-w-0\b/);
    const trigger = screen.getByRole("combobox", { name: "Strategy" });
    expect(trigger.getAttribute("title")).toBe(LONG_TITLE);
    // The chosen strategy's id rides on the trigger, not on screen, for tests to find (#1004).
    expect(trigger).toHaveAttribute("data-ir-id", IR_ID);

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

describe("BacktestRunSetupDialog from a strategy (#436)", () => {
  const LAST = {
    runId: "run-1",
    start_date: "2025-01-02",
    end_date: "2025-12-31",
    costs: { commission_per_share: 0.005, commission_minimum: 1, slippage_bps: 5 },
    extraEnv: {},
  };

  function renderDialog(props: Partial<React.ComponentProps<typeof BacktestRunSetupDialog>> = {}) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={client}>
        <BacktestRunSetupDialog open onOpenChange={() => undefined} initialIrId="strat-1" {...props} />
      </QueryClientProvider>,
    );
  }

  beforeEach(() => {
    (fetchBacktestSpecs as jest.Mock).mockResolvedValue([
      { ir_id: "strat-1", title: "Leaders", schema_status: "v3" },
      { ir_id: "old-1", title: "Old breakout", schema_status: "legacy" },
    ]);
    (submitBacktest as jest.Mock).mockReset().mockResolvedValue({ job_id: "job-9", run_id: "job-9", status: "pending" });
  });

  it("fills the last run's dates and costs, and queues them as they are", async () => {
    const onQueued = jest.fn();
    renderDialog({ lastRun: LAST, onQueued });
    expect(await screen.findByTestId("backtest-setup-filled")).toHaveTextContent(
      "Settings from the last run (2025-01-02 to 2025-12-31), costs included.",
    );
    expect(screen.getByLabelText("Commission / share ($)")).toHaveValue(0.005);
    expect(screen.getByLabelText("Min commission / order ($)")).toHaveValue(1);
    expect(screen.getByLabelText("Slippage (bps)")).toHaveValue(5);
    await waitFor(() => expect(screen.getByRole("button", { name: "Queue backtest" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Queue backtest" }));
    await waitFor(() => expect(submitBacktest).toHaveBeenCalled());
    expect((submitBacktest as jest.Mock).mock.calls[0]![0]).toMatchObject({
      ir_id: "strat-1",
      start_date: "2025-01-02",
      end_date: "2025-12-31",
      cost_assumptions: LAST.costs,
    });
    await waitFor(() => expect(onQueued).toHaveBeenCalledWith("strat-1", expect.objectContaining({ run_id: "job-9" })));
  });

  it("asks for the costs when the last run's costs can't be entered here", async () => {
    renderDialog({ lastRun: { ...LAST, costs: null } });
    expect(await screen.findByTestId("backtest-setup-filled")).toHaveTextContent("enter its costs");
    expect(screen.getByLabelText("Slippage (bps)")).toHaveValue(null);
  });

  it("does not overwrite costs a person already typed", async () => {
    const { rerender } = renderDialog({ lastRun: null });
    fireEvent.change(screen.getByLabelText("Slippage (bps)"), { target: { value: "9" } });
    const client = new QueryClient();
    rerender(
      <QueryClientProvider client={client}>
        <BacktestRunSetupDialog open onOpenChange={() => undefined} initialIrId="strat-1" lastRun={LAST} />
      </QueryClientProvider>,
    );
    expect(screen.getByLabelText("Slippage (bps)")).toHaveValue(9);
    expect(screen.queryByTestId("backtest-setup-filled")).toBeNull();
  });

  it("drops the filled costs when another strategy is chosen", async () => {
    window.HTMLElement.prototype.hasPointerCapture = jest.fn();
    window.HTMLElement.prototype.scrollIntoView = jest.fn();
    renderDialog({ lastRun: LAST });
    expect(await screen.findByTestId("backtest-setup-filled")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("backtest-setup-strategy")).toHaveTextContent("Leaders"));
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Strategy" }), { key: "Enter" });
    // The list marks the legacy strategy.
    fireEvent.click(await screen.findByRole("option", { name: /Old breakout\s*\(legacy\)/ }));
    await waitFor(() => expect(screen.queryByTestId("backtest-setup-filled")).toBeNull());
    expect(screen.getByLabelText("Slippage (bps)")).toHaveValue(null);
  });

  it("marks the open strategy's problems and legacy strategies", async () => {
    renderDialog({ runNotes: { "strat-1": "not runnable: 2 problems" } });
    await waitFor(() =>
      expect(screen.getByTestId("backtest-setup-strategy")).toHaveTextContent("Leaders (not runnable: 2 problems)"),
    );
  });

  describe("with Learn (#918)", () => {
    const content = learnContentFromSpec({
      glossary: [{ id: "run_backtest", term: "Running a backtest", definition: "Save, then run.", records: [] }],
    });
    function LearnState() {
      const learn = useLearn();
      return <output data-testid="learn-state">{learn?.enabled ? `on:${learn.entry?.topic ?? ""}` : "off"}</output>;
    }
    function renderWithLearn(initialEnabled: boolean) {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      return render(
        <QueryClientProvider client={client}>
          <LearnProvider content={content} storage={null} initialEnabled={initialEnabled}>
            <BacktestRunSetupDialog open onOpenChange={() => undefined} initialIrId="strat-1" lastRun={LAST} />
            <LearnState />
          </LearnProvider>
        </QueryClientProvider>,
      );
    }

    it("Explain this form turns Learn on, opens the form's topic, and keeps the form and what it holds", async () => {
      renderWithLearn(false);
      expect(await screen.findByRole("dialog")).toBeTruthy();
      await screen.findByTestId("backtest-setup-filled");
      fireEvent.click(screen.getByRole("button", { name: "Explain this form" }));
      expect(screen.getByTestId("learn-state")).toHaveTextContent("on:glossary:run_backtest");
      const inline = await screen.findByTestId("backtest-setup-inline");
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(inline).toHaveTextContent("Settings from the last run (2025-01-02 to 2025-12-31), costs included.");
    });

    it("until the form's own topic is served, Explain this form opens what a backtest is", async () => {
      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const backtestOnly = learnContentFromSpec({ glossary: [{ id: "backtest", term: "Backtest", definition: "A replay.", records: [] }] });
      render(
        <QueryClientProvider client={client}>
          <LearnProvider content={backtestOnly} storage={null} initialEnabled={false}>
            <BacktestRunSetupDialog open onOpenChange={() => undefined} initialIrId="strat-1" />
            <LearnState />
          </LearnProvider>
        </QueryClientProvider>,
      );
      fireEvent.click(await screen.findByRole("button", { name: "Explain this form" }));
      expect(screen.getByTestId("learn-state")).toHaveTextContent("on:glossary:backtest");
    });

    it("in Learn mode the form sits in the page with its heading as a tour target", async () => {
      renderWithLearn(true);
      const inline = await screen.findByTestId("backtest-setup-inline");
      expect(inline.querySelector('[data-learn-id="backtest-form"]')).toHaveTextContent("New backtest");
      expect(inline.querySelector('[data-learn-id="backtest-form:costs"]')).toBeTruthy();
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });
});
