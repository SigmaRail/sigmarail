import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { fetchMultiRunCompare } from "../api/backtests";
import { MultiRunCompareView } from "./MultiRunCompareView";

jest.mock("../api/backtests", () => ({ fetchMultiRunCompare: jest.fn() }));

const RUNS = [
  { run_id: "ce1f55b4-04d0-4afa-b796-186cdb201edc", period_start: "2025-12-04", period_end: "2026-12-04", metrics: { total_return: 0.12, sharpe_ratio: 1.2, max_drawdown: 0.179, win_rate: 0.4, expectancy: -0.639, start_equity: 100000 }, points: [], point_count: 0 },
  { run_id: "6fe414f7-8c11-5a7a-a036-d2c4c126757d", period_start: "2025-01-02", period_end: "2025-06-30", metrics: { total_return: 0.05, sharpe_ratio: 0.8, max_drawdown: 0.1, win_rate: 0.5, start_equity: 100000 }, points: [], point_count: 0 },
];
const SUMMARIES = [
  { run_id: RUNS[0]!.run_id, spec_title: "My edit", ir_content_hash: "aaaaaaaa11", schedule: { decide: "at_close", title: "Trade at the close" } },
  { run_id: RUNS[1]!.run_id, spec_title: "check-816", ir_content_hash: "bbbbbbbb22", schedule: { decide: "at_close", title: "Trade at the close" } },
];

it("names runs, says periods differ, marks no winner and has no stray signs (#868)", async () => {
  jest.mocked(fetchMultiRunCompare).mockResolvedValue({ runs: RUNS, count: 2 } as never);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MultiRunCompareView runIds={RUNS.map((r) => r.run_id)} summaries={SUMMARIES} onClose={jest.fn()} />
    </QueryClientProvider>,
  );
  expect(await screen.findByTestId("compare-not-comparable")).toHaveTextContent("they cover different periods");
  expect(screen.getAllByText("My edit").length).toBeGreaterThan(0);
  expect(screen.queryByText(/ce1f55b4…/)).toBeNull();
  expect(screen.getByTestId("compare-differences")).toHaveTextContent("Strategy revision");
  const text = document.body.textContent ?? "";
  expect(text).not.toContain("★");
  expect(text).not.toContain("+-");
  expect(text).not.toContain("+17.90%");
  expect(text).toContain("−17.90%");
  expect(text).toContain("−0.639 × average loss");
});
