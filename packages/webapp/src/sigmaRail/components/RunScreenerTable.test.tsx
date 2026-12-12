import { render, screen } from "@testing-library/react";
import { formatDateTime } from "../lib/format";
import type { BacktestRunSummary } from "../types";
import { RunScreenerTable } from "./RunScreenerTable";

const FAILED = {
  run_id: "bab644f2-1111-2222-3333-444455556666",
  ir_id: "check-816-ttb-at-close",
  spec_title: "Check 816",
  status: "failed",
  run_timestamp: "2026-12-09T12:21:00",
} as BacktestRunSummary;

function renderTable() {
  render(
    <RunScreenerTable
      runs={[FAILED]}
      selectedRunId={null}
      onSelectRun={() => undefined}
      checkedRunIds={[]}
      onToggleCheck={() => undefined}
      onViewLog={() => undefined}
    />,
  );
}

describe("the runs table's time and log button (#1004, designer)", () => {
  it("writes the run's time by the shared rule, never as an ISO stamp", () => {
    renderTable();
    expect(screen.getAllByText(formatDateTime("2026-12-09T12:21:00")).length).toBeGreaterThan(0);
    expect(screen.queryByText("2026-12-09T12:21")).toBeNull();
  });

  it("names the log button by the strategy and time, not the run id", () => {
    renderTable();
    const name = `View log for Check 816, ${formatDateTime("2026-12-09T12:21:00")}`;
    expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /bab644f2/ })).toBeNull();
  });
});
