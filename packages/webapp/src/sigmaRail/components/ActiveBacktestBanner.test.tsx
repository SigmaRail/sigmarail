import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { BacktestJobListItem } from "../types";
import { ActiveBacktestBanner } from "./ActiveBacktestBanner";

function renderBanner(jobs: BacktestJobListItem[]) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ActiveBacktestBanner jobs={jobs} strategyNames={{ "strat-mxgs5djb-6iza": "RS leaders" }} onViewLog={jest.fn()} />
    </QueryClientProvider>,
  );
}

describe("a run in progress reads in plain words (#861)", () => {
  it("names the strategy, not its id, and never shows a raw log line", () => {
    renderBanner([
      {
        job_id: "ce1f55b4-04d0-4afa-b796-186cdb201edc",
        ir_id: "strat-mxgs5djb-6iza",
        status: "running",
        phase: { code: "simulating", title: "Simulating" },
        sessions: { done: 70, total: 252, date: "2026-03-14" },
        last_log_line: "equity/usa/daily/mlab.zip (8072 bytes)",
      },
    ]);
    expect(screen.getByTestId("active-run-name")).toHaveTextContent("RS leaders");
    expect(screen.queryByText("strat-mxgs5djb-6iza")).toBeNull();
    expect(screen.queryByText(/mlab\.zip/)).toBeNull();
    expect(screen.getByTestId("active-run-progress")).toHaveTextContent("Simulating 2026-03-14, session 70 of 252");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "28");
  });

  it("says when a run waits for its turn or prepares data, with no percentage", () => {
    renderBanner([
      { job_id: "job-a-0001", ir_id: "strat-mxgs5djb-6iza", status: "pending", phase: { code: "waiting", title: "Waiting for its turn" } },
      { job_id: "job-b-0002", ir_id: "strat-mxgs5djb-6iza", status: "running", phase: { code: "preparing", title: "Preparing data" }, progress_pct: 0 },
    ]);
    const lines = screen.getAllByTestId("active-run-progress").map((el) => el.textContent);
    expect(lines).toEqual(["Waiting for its turn", "Preparing data"]);
    for (const bar of screen.getAllByRole("progressbar")) expect(bar).not.toHaveAttribute("aria-valuenow");
  });
});
