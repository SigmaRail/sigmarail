import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { fetchRunEquityCurve, fetchRunOrders } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { DayZeroShiftedTimelinePanel, pct, sessionDates } from "./DayZeroShiftedTimelinePanel";
import { formatDate } from "../../lib/format";

jest.mock("../../api/backtests", () => ({ fetchRunEquityCurve: jest.fn(), fetchRunOrders: jest.fn() }));
jest.mock("../../api/screens", () => ({ fetchAsOfRange: jest.fn() }));

/** Every calendar date from `from` to `to`, inclusive. */
function calendar(from: string, to: string): string[] {
  const out: string[] = [];
  for (let t = Date.parse(`${from}T00:00:00Z`); t <= Date.parse(`${to}T00:00:00Z`); t += 86_400_000) {
    out.push(new Date(t).toISOString().slice(0, 10));
  }
  return out;
}
const weekday = (d: string) => ![0, 6].includes(new Date(`${d}T00:00:00Z`).getUTCDay());

// The curve has a point for every calendar day, weekends and Presidents' Day (2025-02-17) included.
const CURVE = calendar("2025-02-07", "2025-02-25");
const HOLIDAY = "2025-02-17";
const SESSIONS = CURVE.filter((d) => weekday(d) && d !== HOLIDAY);

function renderPanel({
  isV3,
  buyAt = "2025-02-07T15:00:00Z",
  sessions = SESSIONS,
  pointsNote = null,
}: {
  isV3: boolean;
  buyAt?: string;
  sessions?: string[] | Promise<string[]>;
  pointsNote?: string | null;
}) {
  (fetchRunEquityCurve as jest.Mock).mockResolvedValue({
    points_note: pointsNote,
    points: CURVE.map((d, i) => ({ t: Date.parse(`${d}T21:00:00Z`) / 1000, equity: 100_000 + i * 100 })),
  });
  (fetchRunOrders as jest.Mock).mockResolvedValue({
    orders: [{ status: "filled", direction: "buy", time: Date.parse(buyAt) / 1000 }],
  });
  (fetchAsOfRange as jest.Mock).mockImplementation(() =>
    sessions instanceof Promise ? sessions : Promise.resolve([...sessions].reverse()),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DayZeroShiftedTimelinePanel runId="run-1" isV3={isV3} />
    </QueryClientProvider>,
  );
}

/** The table's "Day N" for each date it shows, in order. */
function dayRows(): Array<[string, string]> {
  return screen
    .getAllByRole("row")
    .slice(1)
    .map((row) => {
      const cells = row.querySelectorAll("td");
      return [cells[0]!.textContent!.trim(), cells[1]!.textContent!.trim()] as [string, string];
    });
}

describe("sessionDates (issue #444)", () => {
  it("drops weekends while the calendar is unknown", () => {
    expect(sessionDates(["2025-01-24", "2025-01-25", "2025-01-26", "2025-01-27"])).toEqual(["2025-01-24", "2025-01-27"]);
  });

  it("uses the calendar where it reaches, and weekdays beyond it", () => {
    const sessions = new Set(["2025-02-13", "2025-02-14", "2025-02-18"]);
    expect(
      sessionDates(["2025-02-12", "2025-02-13", "2025-02-14", "2025-02-15", "2025-02-17", "2025-02-18", "2025-02-19", "2025-02-22"], sessions),
    ).toEqual(["2025-02-12", "2025-02-13", "2025-02-14", "2025-02-18", "2025-02-19"]);
  });
});

describe("DayZeroShiftedTimelinePanel (issue #444)", () => {
  beforeEach(() => jest.clearAllMocks());

  it("numbers a version 3 run's sessions, skipping weekends and holidays, with no time stop", async () => {
    renderPanel({ isV3: true });
    await waitFor(() => expect(dayRows().length).toBeGreaterThan(0));
    const rows = dayRows();
    // Dates read as the page writes them (#1003 step 7); lib/format's own tests pin that form.
    expect(rows.map(([, date]) => date)).toEqual(SESSIONS.map((d) => formatDate(d)));
    expect(rows.slice(0, 7)).toEqual([
      ["Day 0", "7 Feb 2025"],
      ["Day 1", "10 Feb 2025"],
      ["Day 2", "11 Feb 2025"],
      ["Day 3", "12 Feb 2025"],
      ["Day 4", "13 Feb 2025"],
      ["Day 5", "14 Feb 2025"],
      ["Day 6", "18 Feb 2025"],
    ]);
    expect(screen.queryByText(/Time-Stop/)).toBeNull();
  });

  it("leaves the summary note to the drawdown chart on the same page (#1394)", async () => {
    const note =
      "This chart uses equity from a backtest's summary. Those points can be up to about a week apart, so a short rise or fall may not show.";
    renderPanel({ isV3: true, pointsNote: note });
    await waitFor(() => expect(dayRows().length).toBeGreaterThan(0));
    expect(screen.queryByText(note)).toBeNull();
    expect(screen.queryByTestId("points-note")).toBeNull();
  });

  it("starts Day 0 at the next session when the first buy's date isn't one", async () => {
    renderPanel({ isV3: true, buyAt: "2025-02-15T01:00:00Z" });
    await waitFor(() => expect(dayRows().length).toBeGreaterThan(0));
    expect(dayRows()[0]).toEqual(["Day 0", "18 Feb 2025"]);
  });

  it("keeps sessions after the calendar's newest date", async () => {
    renderPanel({ isV3: true, sessions: SESSIONS.filter((d) => d <= "2025-02-20") });
    await waitFor(() => expect(dayRows().length).toBeGreaterThan(0));
    expect(dayRows().map(([, date]) => date).slice(-3)).toEqual(["21 Feb 2025", "24 Feb 2025", "25 Feb 2025"]);
  });

  it("waits for the calendar before numbering a version 3 run", async () => {
    renderPanel({ isV3: true, sessions: new Promise<string[]>(() => undefined) });
    await waitFor(() => expect(fetchRunEquityCurve).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryAllByRole("row")).toHaveLength(0);
  });

  it("keeps the schema 2 panel as it was", async () => {
    renderPanel({ isV3: false });
    await waitFor(() => expect(dayRows().length).toBeGreaterThan(0));
    expect(dayRows()[1]).toEqual(["Day 1", "8 Feb 2025"]);
    expect(screen.getAllByText(/Time-Stop/).length).toBeGreaterThan(0);
    expect(fetchAsOfRange).not.toHaveBeenCalled();
  });
});

describe("the days-since-first-buy panel writes returns by the shared rule (#1003 step 7)", () => {
  it("signs a percent-unit return to one decimal with a true minus", () => {
    expect(pct(1.234)).toBe("+1.2%");
    expect(pct(-0.402)).toBe("−0.4%");
    expect(pct(null)).toBe("—");
  });
});
