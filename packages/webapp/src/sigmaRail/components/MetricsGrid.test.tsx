import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { fetchGlossary } from "../api/glossary";
import type { BacktestReport } from "../types";
import { MetricsGrid } from "./MetricsGrid";

jest.mock("../api/glossary", () => ({ fetchGlossary: jest.fn() }));

const report: BacktestReport = {
  run_id: "run-1",
  metrics: { total_return: 0.155, max_drawdown: -0.1571, sharpe_ratio: 0.591, start_equity: 100000 },
  period: { start: "2020-01-02", end: "2023-12-29" },
};

function renderGrid() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MetricsGrid report={report} />
    </QueryClientProvider>,
  );
}

const cell = (label: string) => screen.getByText(label).parentElement!;

// #1003: the Metrics grid names each measure as the glossary does and writes it by its rule.
describe("MetricsGrid (#1003)", () => {
  it("names a measure by the served glossary term and writes it by the measures table", async () => {
    jest.mocked(fetchGlossary).mockResolvedValue([
      { id: "max_drawdown", term: "Worst drawdown", definition: "…", records: [] },
      { id: "total_return", term: "Total return", definition: "…", records: [] },
    ]);
    renderGrid();
    expect(within(await screen.findByText("Worst drawdown").then((el) => el.parentElement!)).getByText("15.7%")).toBeTruthy();
    expect(within(cell("Total return")).getByText("+15.5%")).toBeTruthy();
    expect(within(cell("Sharpe")).getByText("0.59")).toBeTruthy();
    expect(within(cell("Start equity")).getByText("$100,000")).toBeTruthy();
  });

  it("leaves out alpha, beta and information ratio, which the benchmark panel below shows", async () => {
    jest.mocked(fetchGlossary).mockResolvedValue([]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MetricsGrid report={{ ...report, metrics: { total_return: 0.155, alpha: null, beta: null, information_ratio: 0.15 } }} />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("+15.5%")).toBeTruthy();
    expect(screen.queryByText(/^Alpha|^Beta|^Information ratio/)).toBeNull();
    expect(screen.queryByText(/not recorded/)).toBeNull();
  });

  it("shows no label before the glossary has loaded: it says the metrics are loading", () => {
    jest.mocked(fetchGlossary).mockReturnValue(new Promise(() => undefined));
    renderGrid();
    expect(screen.getByTestId("metrics-state")).toHaveTextContent(/^Loading the metrics…/);
    expect(screen.queryByText("15.7%")).toBeNull();
    expect(screen.queryByText("Sharpe")).toBeNull();
  });

  it("keeps the card of a measure the run didn't record, showing the missing mark (designer on c2b3f1a7)", async () => {
    jest.mocked(fetchGlossary).mockResolvedValue([]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MetricsGrid report={{ ...report, metrics: { ...report.metrics, sortino_ratio: null } }} />
      </QueryClientProvider>,
    );
    const value = within(await screen.findByText("Sortino").then((el) => el.parentElement!)).getByText("—");
    expect(value).toHaveAttribute("title", "Not recorded for this run");
    expect(screen.getByLabelText("Sortino: not recorded for this run")).toHaveTextContent("Sortino—");
  });
});

