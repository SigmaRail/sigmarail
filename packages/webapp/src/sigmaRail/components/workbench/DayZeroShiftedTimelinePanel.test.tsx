import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { resizeAll, resizeObservers, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
import { fetchRunEquityCurve, fetchRunOrders } from "../../api/backtests";
import { fetchAsOfRange } from "../../api/screens";
import { DayZeroShiftedTimelinePanel, pct, returnTicks, sessionDates } from "./DayZeroShiftedTimelinePanel";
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
  equity = (i) => 100_000 + i * 100,
  curve = CURVE,
}: {
  isV3: boolean;
  buyAt?: string;
  sessions?: string[] | Promise<string[]>;
  pointsNote?: string | null;
  /** The account's equity at the curve's i-th calendar day. */
  equity?: (i: number) => number;
  /** The calendar days the equity curve has a point for. */
  curve?: string[];
}) {
  (fetchRunEquityCurve as jest.Mock).mockResolvedValue({
    points_note: pointsNote,
    points: curve.map((d, i) => ({ t: Date.parse(`${d}T21:00:00Z`) / 1000, equity: equity(i) })),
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

describe("the return axis is worked out from the run's own returns (#1467)", () => {
  beforeEach(() => jest.clearAllMocks());

  /** The chart's axis labels, lowest first. They are the only right-aligned text in the chart. */
  const axisLabels = () =>
    Array.from(document.querySelectorAll('svg text[text-anchor="end"]'))
      .map((label) => label.textContent!);
  const gridLines = () => document.querySelectorAll("svg line.stroke-line").length;

  it("labels a 20% fall down to −20%, with a grid line beside each label", async () => {
    // Day 0 is 100,000 and the last of the 12 sessions (the curve's 19th day) is 80,000.
    renderPanel({ isV3: true, equity: (i) => 100_000 - (i * 20_000) / 18 });
    await waitFor(() => expect(dayRows().length).toBe(12));
    expect(axisLabels()).toEqual(["−20.0%", "−15.0%", "−10.0%", "−5.0%", "0.0%"]);
    expect(gridLines()).toBe(5);
  });

  it("labels a 60% gain up to +60%, a label every 10%", async () => {
    renderPanel({ isV3: true, equity: (i) => 100_000 + (i * 60_000) / 18 });
    await waitFor(() => expect(dayRows().length).toBe(12));
    expect(axisLabels()).toEqual(["0.0%", "+10.0%", "+20.0%", "+30.0%", "+40.0%", "+50.0%", "+60.0%"]);
    expect(gridLines()).toBe(7);
  });

  it("gives a run that stays within 1% five labels that all read differently", async () => {
    // Between −0.4% (the curve's 4th day, a Monday) and +0.6% (its last day).
    renderPanel({ isV3: true, equity: (i) => (i === 3 ? 99_600 : i === 18 ? 100_600 : 100_000) });
    await waitFor(() => expect(dayRows().length).toBe(12));
    expect(axisLabels()).toEqual(["−1.0%", "−0.5%", "0.0%", "+0.5%", "+1.0%"]);
  });

  it("puts the line's lowest and highest points on the first and last labels' grid lines", async () => {
    renderPanel({ isV3: true, equity: (i) => 100_000 - (i * 20_000) / 18 });
    await waitFor(() => expect(dayRows().length).toBe(12));
    // The plot is 150 high from y = 38: 0% at the top, −20% at the bottom, y = 188.
    const points = document.querySelector("svg polyline")!.getAttribute("points")!.split(" ");
    expect(Number(points[0]!.split(",")[1])).toBeCloseTo(38, 6);
    expect(Number(points[points.length - 1]!.split(",")[1])).toBeCloseTo(188, 6);
  });
});

describe("returnTicks (#1467)", () => {
  it("takes the smallest round step that needs no more than eight labels", () => {
    expect(returnTicks(-20, 0)).toEqual([-20, -15, -10, -5, 0]);
    expect(returnTicks(0, 60)).toEqual([0, 10, 20, 30, 40, 50, 60]);
    expect(returnTicks(-4, 16)).toEqual([-5, 0, 5, 10, 15, 20]);
    expect(returnTicks(-1, 6)).toEqual([-1, 0, 1, 2, 3, 4, 5, 6]);
    expect(returnTicks(0, 3.5)).toEqual([0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5]);
  });

  it("reaches past a low or high that falls between two steps", () => {
    expect(returnTicks(-20.3, 2.1)).toEqual([-25, -20, -15, -10, -5, 0, 5]);
    expect(returnTicks(-3.2, 187)).toEqual([-50, 0, 50, 100, 150, 200]);
    // 0.6 * 100 is 60.00000000000001 in floating point; that is still 60, not a reason to reach 70.
    expect(returnTicks(0, 0.6 * 100)).toEqual([0, 10, 20, 30, 40, 50, 60]);
  });

  it("always includes 0, once, when the returns are all above or all below it", () => {
    expect(returnTicks(12, 31)).toEqual([0, 5, 10, 15, 20, 25, 30, 35]);
    expect(returnTicks(-31, -12)).toEqual([-35, -30, -25, -20, -15, -10, -5, 0]);
  });

  it("adds a label on the side with less room when a step would leave fewer than five", () => {
    expect(returnTicks(0, 15)).toEqual([0, 5, 10, 15, 20]);
    expect(returnTicks(-15, 0)).toEqual([-20, -15, -10, -5, 0]);
    expect(returnTicks(-0.4, 0.6)).toEqual([-1, -0.5, 0, 0.5, 1]);
  });

  it("gives a flat run five labels half a percent apart, the smallest step one decimal can show", () => {
    expect(returnTicks(0, 0)).toEqual([-1, -0.5, 0, 0.5, 1]);
    expect(returnTicks(-0.01, 0.02)).toEqual([-1, -0.5, 0, 0.5, 1]);
    expect(returnTicks(0, 0).map((v) => pct(v))).toEqual(["−1.0%", "−0.5%", "0.0%", "+0.5%", "+1.0%"]);
  });
});

describe("the chart reads in both themes and at any width (#1485)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    stubBrowserLayout();
  });

  const chart = () => document.querySelector("svg")!;
  const labels = () => Array.from(chart().querySelectorAll("text"));
  const label = (text: RegExp) => labels().find((el) => text.test(el.textContent!))!;
  /** The day numbers under the chart: the centred labels that are whole numbers. */
  const dayLabels = () =>
    labels()
      .filter((el) => el.getAttribute("text-anchor") === "middle" && /^\d+$/.test(el.textContent!))
      .map((el) => el.textContent);

  // The default theme's colours as the stylesheet sets them, light (`:root`, shared with Ocean) and dark (`.dark`).
  const css = readFileSync(join(__dirname, "../../../styles.css"), "utf8");
  const theme = (selector: string) => {
    const block = css.slice(css.indexOf(`${selector} {`)).split("}")[0]!;
    return (token: string): [number, number, number] => {
      const [, h, s, l] = block.match(new RegExp(`--${token}:\\s*([\\d.]+)\\s+([\\d.]+)%\\s+([\\d.]+)%`))!;
      return [Number(h), Number(s) / 100, Number(l) / 100];
    };
  };
  /** WCAG relative luminance of an HSL colour. */
  const luminance = ([h, s, l]: [number, number, number]) => {
    const a = s * Math.min(l, 1 - l);
    const channel = (n: number) => {
      const k = (n + h / 30) % 12;
      const c = l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    };
    return 0.2126 * channel(0) + 0.7152 * channel(8) + 0.0722 * channel(4);
  };
  const contrast = (a: [number, number, number], b: [number, number, number]) => {
    const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y) as [number, number];
    return (light + 0.05) / (dark + 0.05);
  };
  // The stylesheet colour behind each class a label is coloured with (tailwind.config.ts).
  const TOKEN: Record<string, string> = {
    "fill-ink": "foreground",
    "fill-ink-muted": "muted-foreground",
    "fill-current text-warn": "caution",
  };

  it("works a contrast out the way WCAG does", () => {
    // White on black is 21:1; mid grey (50% lightness, luminance 0.2140) on white is 1.05 / 0.2640.
    expect(contrast([0, 0, 1], [0, 0, 0])).toBeCloseTo(21, 6);
    expect(contrast([0, 0, 0.5], [0, 0, 1])).toBeCloseTo(3.98, 2);
  });

  it("colours every label, mark and line from the theme, with no fixed colour left", async () => {
    // A schema 2 run, so the Day 10 mark is drawn too.
    renderPanel({ isV3: false });
    await waitFor(() => expect(dayRows().length).toBe(19));
    expect(chart().querySelectorAll('[fill^="#"], [stroke^="#"], [stop-color^="#"]').length).toBe(0);

    const axis = labels().filter((el) => el.getAttribute("text-anchor") === "end");
    expect(axis.length).toBe(5);
    for (const el of axis) expect(el.getAttribute("class")).toBe("fill-ink-muted");
    expect(dayLabels()).toEqual(["0", "2", "4", "6", "8", "10", "12", "14", "16", "18"]);
    for (const el of labels().filter((el) => /^\d+$/.test(el.textContent!))) {
      expect(el.getAttribute("class")).toBe("fill-ink-muted");
    }
    expect(label(/^First buy$/).getAttribute("class")).toBe("fill-ink-muted");
    expect(label(/^Best /).getAttribute("class")).toBe("fill-ink");
    expect(label(/Time-Stop/).getAttribute("class")).toBe("fill-current text-warn");

    // Grid lines are solid and 1 px, in the border's colour.
    const grid = Array.from(chart().querySelectorAll("line.stroke-line"));
    expect(grid.length).toBe(5);
    for (const el of grid) {
      expect(el.getAttribute("stroke-width")).toBe("1");
      expect(el.hasAttribute("stroke-dasharray")).toBe(false);
    }
    expect(chart().querySelector("polyline")!.getAttribute("class")).toBe("stroke-accent");
    // The 0% line and the day 0 line; the Day 10 line is the only dashed one.
    expect(chart().querySelectorAll("line.stroke-ink-muted").length).toBe(2);
    expect(Array.from(chart().querySelectorAll("line[stroke-dasharray]")).map((el) => el.getAttribute("class"))).toEqual([
      "stroke-warn",
    ]);
    // Equity rises every day, so the last of the 19 days is the best: a hollow ring, 2 px, r 4.5.
    const points = Array.from(chart().querySelectorAll("circle"));
    expect(points.map((el) => el.getAttribute("class"))).toEqual([
      ...Array(18).fill("fill-accent stroke-surface"),
      "fill-surface stroke-accent",
    ]);
    expect(points.map((el) => el.getAttribute("r"))).toEqual(["4", ...Array(17).fill("2.5"), "4.5"]);
    expect(points[18]!.getAttribute("stroke-width")).toBe("2");
  });

  it.each([
    ["light", "[data-theme-preset='ocean']"],
    ["dark", ".dark"],
  ])("gives every label at least 4.5:1 against the card in the %s theme", async (_name, selector) => {
    renderPanel({ isV3: false });
    await waitFor(() => expect(dayRows().length).toBe(19));
    const colour = theme(selector);
    // 5 return labels, 10 day numbers, "First buy", "Best" and the Day 10 mark.
    expect(labels().length).toBe(18);
    for (const el of labels()) {
      const token = TOKEN[el.getAttribute("class") ?? ""];
      expect({ label: el.textContent, token }).toEqual({ label: el.textContent, token: expect.any(String) });
      expect(contrast(colour(token!), colour("background"))).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("draws one unit to one pixel, so labels are 11 px at the narrowest and the widest width", async () => {
    renderPanel({ isV3: false });
    await waitFor(() => expect(dayRows().length).toBe(19));
    // 247 wide leaves 168 for 18 steps, so day numbers 2 apart (18.7 px) would touch and every
    // 5th is written: 4 of them, with 5 return labels and 3 marks. 1,100 wide has room for all 10.
    for (const [width, count] of [[247, 12], [1100, 18]] as const) {
      act(() => resizeAll(width, 208));
      expect(chart().getAttribute("viewBox")).toBe(`0 0 ${width} 208`);
      expect(labels().map((el) => el.getAttribute("font-size"))).toEqual(Array(count).fill("11"));
    }
    // Narrower than 200 px the chart scrolls sideways; it is never squeezed below that.
    expect(chart().getAttribute("class")).toContain("min-w-[200px]");
    expect(chart().parentElement!.className).toContain("overflow-x-auto");
  });

  it("lets the keyboard reach the sideways scroll, named by the panel's title", async () => {
    renderPanel({ isV3: true });
    await waitFor(() => expect(dayRows().length).toBe(12));
    const scroller = chart().parentElement!;
    expect(scroller.getAttribute("tabindex")).toBe("0");
    expect(scroller.getAttribute("role")).toBe("group");
    const title = document.getElementById(scroller.getAttribute("aria-labelledby")!)!;
    expect(title.textContent!.trim()).toBe("Returns since the first buy");
    expect(screen.getByRole("group", { name: "Returns since the first buy" })).toBe(scroller);
  });

  it("uses the size the chart has when it first appears", async () => {
    const measured = jest
      .spyOn(Element.prototype, "getBoundingClientRect")
      .mockReturnValue({ width: 500, height: 208 } as DOMRect);
    try {
      renderPanel({ isV3: true });
      await waitFor(() => expect(dayRows().length).toBe(12));
      expect(chart().getAttribute("viewBox")).toBe("0 0 500 208");
    } finally {
      measured.mockRestore();
    }
  });

  it("ignores a measurement with no width or no height", async () => {
    renderPanel({ isV3: true });
    await waitFor(() => expect(dayRows().length).toBe(12));
    act(() => resizeAll(247, 208));
    for (const [width, height] of [[0, 0], [0, 208], [300, 0]] as const) {
      act(() => resizeAll(width, height));
      expect(chart().getAttribute("viewBox")).toBe("0 0 247 208");
    }
  });

  it("stops watching the chart's size when the panel goes", async () => {
    const { unmount } = renderPanel({ isV3: true });
    await waitFor(() => expect(dayRows().length).toBe(12));
    const svg = chart();
    const watching = () => resizeObservers.filter(({ elements }) => elements.has(svg)).length;
    expect(watching()).toBe(1);
    unmount();
    expect(watching()).toBe(0);
  });

  it("writes fewer day numbers when 90 days share a narrow chart", async () => {
    // 101 weekdays, all sessions; a flat run, so the return labels are −1.0% to +1.0%.
    const curve = calendar("2025-02-07", "2025-06-27");
    renderPanel({ isV3: true, curve, sessions: curve.filter(weekday), equity: () => 100_000 });
    await waitFor(() => expect(dayRows().length).toBe(31));
    fireEvent.click(screen.getByRole("button", { name: "90 days" }));
    await waitFor(() => expect(dayRows().length).toBe(91));

    // 247 wide: 43 for the return labels (5 characters at 6.6, rounded up, plus 10) and 36 on the
    // right leave 168 for 90 steps, 1.87 px a day. A two-digit number needs 2 × 6.6 + 6 = 19.2 px,
    // so every 5th (9.3 px) and every 10th (18.7 px) would touch; every 20th (37.3 px) doesn't.
    act(() => resizeAll(247, 208));
    expect(dayLabels()).toEqual(["0", "20", "40", "60", "80"]);

    // 1,100 wide leaves 1,021: every 5th day is 56.7 px apart, as before.
    act(() => resizeAll(1100, 208));
    expect(dayLabels()).toEqual(Array.from({ length: 19 }, (_, i) => String(i * 5)));
  });

  it("keeps a \"Best\" label on the last day inside a narrow chart", async () => {
    // Equity rises every day, so the best day is the last: +1.8% on day 11.
    renderPanel({ isV3: true });
    await waitFor(() => expect(dayRows().length).toBe(12));
    act(() => resizeAll(247, 208));
    const best = label(/^Best /);
    expect(best.textContent).toBe("Best (+1.8%)");
    // The last day is at 247 − 36 = 211. The label is 12 characters, 79.2 px, so centred there it
    // would end at 250.6; it is centred at 247 − 39.6 instead.
    expect(Number(best.getAttribute("x"))).toBeCloseTo(207.4, 6);
    expect(best.getAttribute("text-anchor")).toBe("middle");
  });
});

describe("the chart's labels never cover each other (#1485)", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    stubBrowserLayout();
  });

  const chart = () => document.querySelector("svg")!;
  const labels = () => Array.from(chart().querySelectorAll("text"));
  const label = (text: RegExp) => labels().find((el) => text.test(el.textContent!))!;
  const points = () => Array.from(chart().querySelectorAll("circle"));

  /**
   * The space a label takes: 6.6 px a character (0.6 of its 11 px), from 9 px above its baseline
   * to 3 px below it.
   */
  const box = (el: Element) => {
    const [x, y, width] = [Number(el.getAttribute("x")), Number(el.getAttribute("y")), el.textContent!.length * 6.6];
    const anchor = el.getAttribute("text-anchor");
    const left = anchor === "end" ? x - width : anchor === "middle" ? x - width / 2 : x;
    return { text: el.textContent!, left, right: left + width, top: y - 9, bottom: y + 3 };
  };
  /** Each pair of labels on the same height that touch or come within 4 px side by side. */
  const clashes = () => {
    const boxes = labels().map(box);
    return boxes.flatMap((a, i) =>
      boxes
        .slice(i + 1)
        .filter((b) => a.left < b.right + 4 && b.left < a.right + 4 && a.top < b.bottom && b.top < a.bottom)
        .map((b) => `${a.text} / ${b.text}`),
    );
  };
  /** The labels that leave a chart `width` wide. */
  const outside = (width: number) =>
    labels()
      .map(box)
      .filter((b) => b.left < 0 || b.right > width)
      .map((b) => b.text);

  // A curve with a point on every weekday, and all of them sessions: its i-th point is day i.
  const WEEKDAYS = calendar("2025-02-07", "2025-06-27").filter(weekday);
  // Schema 2 counts calendar days, so there the i-th point of a daily curve is day i.
  const DAILY = calendar("2025-02-07", "2025-06-27");
  const ninetyDays = async () => {
    fireEvent.click(screen.getByRole("button", { name: "90 days" }));
    await waitFor(() => expect(dayRows().length).toBe(91));
  };

  it("gives each line's name its own row above the plot on a schema 2 run", async () => {
    // 30 days, 247 wide; the best day is day 20 at +2.0%, the top of the return labels.
    renderPanel({ isV3: false, curve: DAILY, equity: (i) => (i === 20 ? 102_000 : 100_000 + 40 * i) });
    await waitFor(() => expect(dayRows().length).toBe(31));
    act(() => resizeAll(247, 208));
    expect(clashes()).toEqual([]);
    expect(outside(247)).toEqual([]);

    // "+2.0%" is the longest return label: the plot starts at 5 × 6.6 = 33, plus 10, and is 168 wide.
    const firstBuy = label(/^First buy$/);
    expect([firstBuy.getAttribute("x"), firstBuy.getAttribute("y"), firstBuy.getAttribute("text-anchor")]).toEqual([
      "43",
      "11",
      null,
    ]);
    // Day 10 is at 43 + 168 / 3 = 99, and its 118.8 px name fits around it.
    const stop = label(/Time-Stop/);
    expect([Number(stop.getAttribute("x")), stop.getAttribute("y"), stop.getAttribute("text-anchor")]).toEqual([
      99,
      "25",
      "middle",
    ]);
    // Both rows take 52 px, so the plot's top, where day 20 is, is at 52 and "Best" 10 above it.
    const best = label(/^Best /);
    expect(best.textContent).toBe("Best (+2.0%)");
    expect([Number(best.getAttribute("x")), best.getAttribute("y")]).toEqual([43 + (168 * 20) / 30, "42"]);
    expect(points()[1]!.getAttribute("cy")).toBe("52");
  });

  it("keeps the labels apart on a schema 2 run that never rises above day 0", async () => {
    // Day 0 is the best day at 0.0%; the run falls 0.1% a day to −3.0%.
    renderPanel({ isV3: false, curve: DAILY, equity: (i) => 100_000 - 100 * i });
    await waitFor(() => expect(dayRows().length).toBe(31));
    act(() => resizeAll(247, 208));
    expect(clashes()).toEqual([]);
    expect(outside(247)).toEqual([]);
    // "Best (0.0%)" is 72.6 px and day 0 is on the plot's left edge at 43, so it starts there.
    const best = label(/^Best /);
    expect(best.textContent).toBe("Best (0.0%)");
    expect(Number(best.getAttribute("x"))).toBeCloseTo(43 + 36.3, 6);
  });

  it("keeps \"Best\" on day 1 clear of \"First buy\" and the return labels", async () => {
    renderPanel({ isV3: true, curve: WEEKDAYS, sessions: WEEKDAYS, equity: (i) => (i === 1 ? 101_400 : i === 0 ? 100_000 : 100_500) });
    await waitFor(() => expect(dayRows().length).toBe(31));
    act(() => resizeAll(247, 208));
    expect(clashes()).toEqual([]);
    expect(outside(247)).toEqual([]);
    // Day 1 is at 43 + 168 / 30 = 48.6; centred there the 79.2 px label would start at 9, over the
    // return labels. Its left edge stays on the plot's left edge, 43.
    const best = label(/^Best /);
    expect(best.textContent).toBe("Best (+1.4%)");
    expect(Number(best.getAttribute("x"))).toBeCloseTo(43 + 39.6, 6);
    // A version 3 run has one row above the plot, 38 px.
    expect(label(/^First buy$/).getAttribute("y")).toBe("11");
    expect(screen.queryByText(/Time-Stop/)).toBeNull();
    // The labels run −0.5% to +1.5% over 208 − 38 − 32 = 138 px: day 1, +1.4%, is at
    // 38 + 138 × 0.1 / 2 = 44.9 and day 0 at 38 + 138 × 1.5 / 2 = 141.5.
    expect(Number(points()[1]!.getAttribute("cy"))).toBeCloseTo(44.9, 6);
    expect(Number(points()[0]!.getAttribute("cy"))).toBeCloseTo(141.5, 6);
  });

  it("keeps the labels apart on a version 3 run over 90 days in a narrow chart", async () => {
    // Flat but for day 20 at +0.3%.
    renderPanel({ isV3: true, curve: WEEKDAYS, sessions: WEEKDAYS, equity: (i) => (i === 20 ? 100_300 : 100_000) });
    await waitFor(() => expect(dayRows().length).toBe(31));
    await ninetyDays();
    act(() => resizeAll(247, 208));
    expect(clashes()).toEqual([]);
    expect(outside(247)).toEqual([]);
    // Day 20 is at 43 + 168 × 20 / 90 = 80.3; centred there "Best (+0.3%)" would start at 40.7,
    // 3.7 px from the return labels, which end at 37.
    expect(Number(label(/^Best /).getAttribute("x"))).toBeCloseTo(43 + 39.6, 6);
  });

  it("keeps the Day 10 name inside a 200 px chart over 90 days", async () => {
    renderPanel({ isV3: false, curve: DAILY, equity: () => 100_000 });
    await waitFor(() => expect(dayRows().length).toBe(31));
    await ninetyDays();
    act(() => resizeAll(200, 208));
    // The plot is 200 − 43 − 36 = 121 wide, so day 10 is at 43 + 121 / 9 = 56.4. The name is
    // 118.8 px; centred there it would start at −3, so it is centred at 59.4.
    expect(Number(chart().querySelector("line.stroke-warn")!.getAttribute("x1"))).toBeCloseTo(43 + 121 / 9, 6);
    expect(Number(label(/Time-Stop/).getAttribute("x"))).toBeCloseTo(59.4, 6);
    expect(outside(200)).toEqual([]);
  });

  it("draws only day 0, the best day and the picked day when days are under 6 px apart", async () => {
    renderPanel({ isV3: true, curve: WEEKDAYS, sessions: WEEKDAYS, equity: (i) => (i === 20 ? 100_300 : 100_000) });
    await waitFor(() => expect(dayRows().length).toBe(31));
    // 30 days in 247 px are 168 / 30 = 5.6 px apart; in 260 px, 181 / 30 = 6.03.
    act(() => resizeAll(260, 208));
    expect(points().length).toBe(31);
    act(() => resizeAll(247, 208));
    expect(points().length).toBe(2);

    await ninetyDays();
    // 90 days in 247 px are 1.87 px apart.
    const at = () => points().map((el) => Number(Number(el.getAttribute("cx")).toFixed(3)));
    // Day 20 is at 43 + 168 × 20 / 90 = 80.333.
    expect(at()).toEqual([43, 80.333]);
    expect(points().map((el) => [el.getAttribute("r"), el.getAttribute("class")])).toEqual([
      ["4", "fill-accent stroke-surface"],
      ["4.5", "fill-surface stroke-accent"],
    ]);

    // Day 45 has no point until it is picked; its figures show and its point is drawn.
    const days = chart().querySelectorAll("g.cursor-pointer");
    expect(days.length).toBe(91);
    fireEvent.mouseEnter(days[45]!);
    expect(screen.getByText(/^Day 45 \(/)).toBeTruthy();
    expect(at()).toEqual([43, 80.333, 127]);
    expect(points().map((el) => el.getAttribute("r"))).toEqual(["4", "4.5", "5"]);
    fireEvent.mouseLeave(chart());
    expect(points().length).toBe(2);
  });
});
