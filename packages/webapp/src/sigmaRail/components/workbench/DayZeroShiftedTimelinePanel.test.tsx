import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { resizeAll, stubBrowserLayout } from "../../../tests/mocks/browserLayout";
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
  const gridLines = () => document.querySelectorAll('svg line[stroke-dasharray="3 3"]').length;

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
    // The plot is 164 high from y = 24: 0% at the top, −20% at the bottom, y = 188.
    const points = document.querySelector("svg polyline")!.getAttribute("points")!.split(" ");
    expect(Number(points[0]!.split(",")[1])).toBeCloseTo(24, 6);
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

  // The theme's colours as the stylesheet sets them, light (`:root`) and dark (`.dark`).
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
    "fill-current text-warn": "warn-text",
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

    const grid = Array.from(chart().querySelectorAll('line[stroke-dasharray="3 3"]'));
    expect(grid.length).toBe(5);
    for (const el of grid) expect(el.getAttribute("class")).toBe("stroke-line");
    expect(chart().querySelector("polyline")!.getAttribute("class")).toBe("stroke-accent");
    // The 0% line and the day 0 line are the only solid ones.
    const solid = Array.from(chart().querySelectorAll("line:not([stroke-dasharray])"));
    expect(solid.map((el) => el.getAttribute("class"))).toEqual(["stroke-ink-muted", "stroke-ink-muted"]);
    expect(chart().querySelector('line[stroke-dasharray="4 4"]')!.getAttribute("class")).toBe("stroke-warn");
    for (const el of Array.from(chart().querySelectorAll("circle"))) {
      expect(el.getAttribute("class")).toBe("fill-accent stroke-surface");
    }
  });

  it.each([
    ["light", ":root"],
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
    expect(chart().parentElement!.className).toBe("overflow-x-auto");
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
