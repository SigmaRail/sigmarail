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
  // run_timestamp is served in UTC with no zone (#1040, Architect): it reads as that instant in the
  // viewer's zone, never as the viewer's own clock. In UTC the two agree; run behind UTC they don't.
  it("writes the run's time by the shared rule, never as an ISO stamp", () => {
    renderTable();
    expect(screen.getAllByText(formatDateTime(new Date(Date.UTC(2026, 11, 9, 12, 21)))).length).toBeGreaterThan(0);
    expect(screen.queryByText("2026-12-09T12:21")).toBeNull();
  });

  it("names the log button by the strategy and time, not the run id", () => {
    renderTable();
    const name = `View log for Check 816, ${formatDateTime(new Date(Date.UTC(2026, 11, 9, 12, 21)))}`;
    expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /bab644f2/ })).toBeNull();
  });
});
