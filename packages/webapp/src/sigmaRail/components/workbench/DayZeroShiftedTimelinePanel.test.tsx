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
    source: "order_events",
    orders: [{ status: "filled", direction: "buy", time: Date.parse(buyAt) / 1000 }],
  });
  (fetchAsOfRange as jest.Mock).mockImplementation(() =>
    sessions instanceof Promise ? sessions : Promise.resolve([...sessions].reverse()),
  );
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DayZeroShiftedTimelinePanel runId="run-1" isV3={isV3} totalOrders={1} />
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

describe("returns since the first buy (#1460)", () => {
  beforeEach(() => jest.clearAllMocks());

  const LINE =
    "Day 0 is the day of this run's first buy, or the next trading day with an equity value. Returns are for the whole account, measured from its equity on day 0.";
  const BOUGHT_NOTHING = "This run didn't buy anything, so there is no first buy to count from.";
  const NOT_SHOWN =
    "Returns since the first buy can't be calculated because this run's orders don't show when it first bought, or whether it did.";
  const NO_DAY_0 =
    "Returns since the first buy can't be calculated because this run's equity on the day of its first buy isn't available.";
  const NO_HISTORY =
    "Returns since the first buy can't be calculated because this run's equity history isn't available.";

  // Monday to Thursday: 100,000, then 101,000, 102,010 and 103,030.10.
  const EQUITY: Array<[string, number]> = [
    ["2025-02-10", 100_000], ["2025-02-11", 101_000], ["2025-02-12", 102_010], ["2025-02-13", 103_030.1],
  ];
  const sec = (iso: string) => Date.parse(iso) / 1000;
  const event = (status: string, direction: string, at = "2025-02-11T15:00:00Z") => ({ status, direction, time: sec(at) });
  const stored = (status: number, direction: number, lastFillTime: string | null = "2025-02-11T15:00:00Z") => ({
    status, direction, time: "2025-02-10T21:00:00Z", lastFillTime,
  });
  const events = (orders: unknown[], truncated = false) => ({ source: "order_events", orders, truncated });
  const result = (orders: unknown[], truncated = false) => ({ source: "backtest_results.orders", orders, truncated });

  function show(orders: unknown, totalOrders: number | null | undefined, equity = EQUITY) {
    (fetchRunEquityCurve as jest.Mock).mockResolvedValue({
      points: equity.map(([d, value]) => ({ t: sec(`${d}T21:00:00Z`), equity: value })),
    });
    (fetchRunOrders as jest.Mock).mockResolvedValue(orders);
    (fetchAsOfRange as jest.Mock).mockResolvedValue(EQUITY.map(([d]) => d));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={client}>
        <DayZeroShiftedTimelinePanel runId="run-1" isV3 totalOrders={totalOrders} />
      </QueryClientProvider>,
    );
  }

  /** The heading and one sentence are all the panel shows: no line, button, tile, chart or table. */
  async function showsOnly(container: HTMLElement, sentence: string) {
    await screen.findByTestId("first-buy-state");
    expect(container.textContent).toBe(`Returns since the first buy${sentence}`);
    expect(screen.queryByRole("button")).toBeNull();
    expect(container.querySelector("svg, table")).toBeNull();
  }

  async function startsOn(date: string) {
    await waitFor(() => expect(dayRows().length).toBeGreaterThan(0));
    expect(dayRows()[0]).toEqual(["Day 0", date]);
  }

  it("counts from a buy after the run's first day, and says what day 0 and the returns are", async () => {
    const { container } = show(events([event("submitted", "buy", "2025-02-10T15:00:00Z"), event("filled", "buy")]), 1);
    await startsOn("11 Feb 2025");
    expect(screen.getByText("Returns since the first buy")).toBeInTheDocument();
    expect(screen.getByText(LINE)).toBeInTheDocument();
    expect(container).toHaveTextContent("Equity at first buy$101,000");
    // 103,030.10 / 101,000 - 1 = 2.01%
    expect(container).toHaveTextContent("Return at day 2+2.0%");
  });

  it("takes the earliest fill, and a partly filled buy counts", async () => {
    show(events([event("filled", "buy", "2025-02-13T15:00:00Z"), event("partiallyFilled", "buy", "2025-02-12T15:00:00Z")]), 2);
    await startsOn("12 Feb 2025");
  });

  it("starts at the next session with equity when the buy's own day has none", async () => {
    show(events([event("filled", "buy")]), 1, EQUITY.filter(([d]) => d !== "2025-02-11"));
    await startsOn("12 Feb 2025");
  });

  it("reads the stored result's fill day, not the day the order was sent", async () => {
    show(result([stored(3, 0, "2025-02-12T14:31:00Z")]), 1);
    await startsOn("12 Feb 2025");
  });

  it("reads a stored time that names no zone as UTC", async () => {
    show(result([stored(2, 0, "2025-02-12T00:30:00")]), 1);
    await startsOn("12 Feb 2025");
  });

  it("keeps a sure buy when a canceled buy's fill came later", async () => {
    show(result([stored(5, 0, "2025-02-13T15:00:00Z"), stored(3, 0, "2025-02-12T15:00:00Z")]), 2);
    await startsOn("12 Feb 2025");
  });

  it("uses a readable buy whatever the report's count says", async () => {
    show(events([event("filled", "buy")]), 0);
    await startsOn("11 Feb 2025");
  });

  it("uses a buy in a cut list of events, which are in time order", async () => {
    show(events([event("filled", "buy")], true), 900);
    await startsOn("11 Feb 2025");
  });

  it.each([
    ["the report counts no orders", events([]), 0],
    ["its only buy was invalid", events([event("invalid", "buy")]), 1],
    ["its orders were canceled or never filled", events([event("submitted", "buy"), event("canceled", "buy"), event("new", "buy")]), 2],
    ["it only sold", events([event("filled", "sell")]), 1],
    ["the stored result holds only a filled sell", result([stored(3, 1)]), 1],
    ["the stored result holds only an invalid buy", result([stored(7, 0, null)]), null],
  ])("says the run didn't buy anything when %s", async (_, orders, total) => {
    const { container } = show(orders, total);
    await showsOnly(container, BOUGHT_NOTHING);
  });

  it.each([
    ["an empty list with an unknown count", events([]), null],
    ["an empty list with no count served", events([]), undefined],
    ["an empty list when the report counts orders", events([]), 4],
    ["a cut list of events with no filled buy", events([event("canceled", "buy")], true), 900],
    ["a cut stored list, which isn't in fill order", result([stored(3, 0)], true), 900],
    ["a status it can't read", events([event("almostFilled", "buy")]), 1],
    ["a direction it can't read", result([{ status: 3, lastFillTime: "2025-02-11T15:00:00Z" }]), 1],
    ["a filled buy with no time, whatever the count", result([stored(3, 0, null)]), 0],
    ["a stored buy canceled after a fill", result([stored(5, 0)]), 1],
    ["a stored buy marked invalid after a fill", result([stored(7, 0)]), 1],
    ["a canceled buy with a fill time it can't read", result([stored(5, 0, "soon"), stored(3, 0)]), 2],
    ["a canceled buy that filled before the first sure one", result([stored(5, 0), stored(3, 0, "2025-02-12T15:00:00Z")]), 2],
    ["orders from an unnamed source", { orders: [event("filled", "sell")] }, 1],
  ])("claims nothing about buying from %s", async (_, orders, total) => {
    const { container } = show(orders, total);
    await showsOnly(container, NOT_SHOWN);
  });

  it.each([
    ["zero on day 0", EQUITY.map(([d, v]) => [d, d === "2025-02-11" ? 0 : v] as [string, number])],
    ["missing from day 0 on", EQUITY.slice(0, 1)],
  ])("shows no return when equity is %s", async (_, equity) => {
    const { container } = show(events([event("filled", "buy")]), 1, equity);
    await showsOnly(container, NO_DAY_0);
  });

  it("names the missing equity history first when nothing is available", async () => {
    const { container } = show(events([]), null, []);
    await showsOnly(container, NO_HISTORY);
  });

  it("says what is loading", () => {
    const { container } = show(new Promise(() => undefined), 1);
    expect(container.textContent).toBe("Returns since the first buyLoading the returns since the first buy…");
  });
});

describe("the days-since-first-buy panel writes returns by the shared rule (#1003 step 7)", () => {
  it("signs a percent-unit return to one decimal with a true minus", () => {
    expect(pct(1.234)).toBe("+1.2%");
    expect(pct(-0.402)).toBe("−0.4%");
    expect(pct(null)).toBe("—");
  });
});
