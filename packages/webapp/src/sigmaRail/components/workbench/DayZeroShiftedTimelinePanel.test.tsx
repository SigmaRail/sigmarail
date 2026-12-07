import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchRunEquityCurve, fetchRunOrders } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { DayZeroShiftedTimelinePanel, sessionDates } from "./DayZeroShiftedTimelinePanel";

jest.mock("../../api/backtests", () => ({ fetchRunEquityCurve: jest.fn(), fetchRunOrders: jest.fn() }));
jest.mock("../../api/screens", () => ({ fetchAsOfRange: jest.fn() }));

// Friday 2025-01-24 is the first buy; the curve also has flat points for the weekend.
const DATES = ["2025-01-24", "2025-01-25", "2025-01-26", "2025-01-27", "2025-01-28", "2025-01-29", "2025-01-30", "2025-01-31",
  "2025-02-01", "2025-02-02", "2025-02-03", "2025-02-04", "2025-02-05", "2025-02-06", "2025-02-07", "2025-02-08", "2025-02-09",
  "2025-02-10", "2025-02-11"];
const SESSIONS = DATES.filter((d) => ![0, 6].includes(new Date(`${d}T00:00:00Z`).getUTCDay()));

function renderPanel(schemaVersion: number | null) {
  (fetchRunEquityCurve as jest.Mock).mockResolvedValue({
    points: DATES.map((d, i) => ({ t: Date.parse(`${d}T21:00:00Z`) / 1000, equity: 100_000 + i * 100 })),
  });
  (fetchRunOrders as jest.Mock).mockResolvedValue({
    orders: [{ status: "filled", direction: "buy", time: Date.parse("2025-01-24T15:00:00Z") / 1000 }],
  });
  (fetchAsOfRange as jest.Mock).mockResolvedValue([...SESSIONS].reverse());
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DayZeroShiftedTimelinePanel runId="run-1" schemaVersion={schemaVersion} />
    </QueryClientProvider>,
  );
}

describe("DayZeroShiftedTimelinePanel (issue #444)", () => {
  beforeEach(() => jest.clearAllMocks());

  it("drops weekend points from the session count", () => {
    expect(sessionDates(["2025-01-24", "2025-01-25", "2025-01-26", "2025-01-27"])).toEqual(["2025-01-24", "2025-01-27"]);
    expect(sessionDates(["2025-01-24", "2025-01-27", "2025-01-28"], new Set(["2025-01-24", "2025-01-28"]))).toEqual([
      "2025-01-24",
      "2025-01-28",
    ]);
  });

  it("counts sessions and marks no time stop for a version 3 run", async () => {
    renderPanel(3);
    await waitFor(() => expect(fetchAsOfRange).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryAllByText("2025-01-27").length).toBeGreaterThan(0));
    expect(screen.queryAllByText("2025-01-25")).toHaveLength(0);
    expect(screen.queryAllByText("2025-01-26")).toHaveLength(0);
    expect(screen.queryByText(/Time-Stop/)).toBeNull();
  });

  it("keeps the schema 2 panel as it was", async () => {
    renderPanel(2);
    await waitFor(() => expect(screen.queryAllByText("2025-01-25").length).toBeGreaterThan(0));
    expect(screen.getAllByText(/Time-Stop/).length).toBeGreaterThan(0);
    expect(fetchAsOfRange).not.toHaveBeenCalled();
  });
});
