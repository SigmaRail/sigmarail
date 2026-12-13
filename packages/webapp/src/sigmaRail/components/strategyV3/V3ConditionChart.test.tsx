import { createEvent, fireEvent, render, screen } from "@testing-library/react";
import {
  V3ConditionChart,
  chartColumns,
  laneMaxima,
  readoutText,
  sessionSpan,
  type ChartPoints,
  type ConditionSeries,
} from "./V3ConditionChart";

const stat = (values: (number | null)[]) => ({ mean: values, least: values, most: values });

/** Five sessions, the third not counted. */
const POINTS: ChartPoints = {
  start: ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06"],
  end: ["2026-03-02", "2026-03-03", "2026-03-04", "2026-03-05", "2026-03-06"],
  sessions: [1, 1, 1, 1, 1],
};
const SERIES: ConditionSeries = {
  left: stat([2402, 2451, null, 2612, 2430]),
  alone: stat([9, 13, null, 61, 11]),
  unknown: stat([120, 129, null, 125, 0]),
};

describe("chartColumns", () => {
  test("one column per session while they fit", () => {
    const cols = chartColumns(POINTS, SERIES, 600);
    expect(cols.map((c) => [c.from, c.to])).toEqual([[0, 0], [1, 1], [2, 2], [3, 3], [4, 4]]);
    expect(cols[1]!.left).toEqual({ least: 2451, most: 2451 });
    expect(cols[2]!.left).toBeNull();
  });

  test("more sessions than pixels: each column holds consecutive sessions, least to most, none dropped", () => {
    const cols = chartColumns(POINTS, SERIES, 2);
    expect(cols.map((c) => [c.from, c.to, c.sessions])).toEqual([[0, 1, 2], [2, 4, 3]]);
    expect(cols[0]!.left).toEqual({ least: 2402, most: 2451 });
    // The uncounted session is skipped inside the column, not read as zero.
    expect(cols[1]!.left).toEqual({ least: 2430, most: 2612 });
    expect(cols[1]!.unknown).toEqual({ least: 0, most: 125 });
    expect(cols[1]!.start).toBe("2026-03-04");
    expect(cols[1]!.end).toBe("2026-03-06");
  });

  test("each lane's largest value; none when no session is counted", () => {
    expect(laneMaxima(chartColumns(POINTS, SERIES, 600))).toEqual({ left: 2612, alone: 61 });
    const none: ConditionSeries = { left: stat([null]), alone: stat([null]), unknown: stat([null]) };
    expect(laneMaxima(chartColumns({ start: ["2026-03-02"], end: ["2026-03-02"], sessions: [1] }, none, 600))).toEqual({ left: null, alone: null });
  });
});

describe("readout", () => {
  test("one session: left, alone and unknown as the counts line writes them", () => {
    expect(readoutText(chartColumns(POINTS, SERIES, 600)[1]!)).toBe("3 Mar 2026: 2,451 left · −13 alone · 129 unknown");
  });

  test("a session with no count", () => {
    expect(readoutText(chartColumns(POINTS, SERIES, 600)[2]!)).toBe("4 Mar 2026: not counted.");
  });

  test("a column holding several sessions: least and most", () => {
    const wide: ChartPoints = { ...POINTS, start: POINTS.start, end: POINTS.end };
    const series: ConditionSeries = { left: stat([2402, 2451, 2410, 2420, 2430]), alone: stat([9, 13, 10, 11, 12]), unknown: stat([120, 129, 121, 122, 123]) };
    expect(readoutText(chartColumns(wide, series, 1)[0]!)).toBe(
      "2–6 Mar 2026, 5 sessions: 2,402–2,451 left · −9 to −13 alone · 120–129 unknown",
    );
  });

  test("a session where the condition removes no row reads as the counts line: none alone", () => {
    const series: ConditionSeries = { left: stat([4518]), alone: stat([0]), unknown: stat([0]) };
    const one: ChartPoints = { start: ["2026-03-03"], end: ["2026-03-03"], sessions: [1] };
    expect(readoutText(chartColumns(one, series, 600)[0]!)).toBe("3 Mar 2026: 4,518 left · none alone · 0 unknown");
  });

  test("spans across months and years", () => {
    expect(sessionSpan("2026-02-27", "2026-03-06")).toBe("27 Feb – 6 Mar 2026");
    expect(sessionSpan("2025-12-30", "2026-01-02")).toBe("30 Dec 2025 – 2 Jan 2026");
  });
});

function renderChart(props: Partial<Parameters<typeof V3ConditionChart>[0]> = {}) {
  const onHover = jest.fn();
  const onPick = jest.fn();
  render(
    <V3ConditionChart
      label="Condition 2"
      state="ready"
      points={POINTS}
      series={SERIES}
      date="2026-03-05"
      hovered={null}
      readout={false}
      onHover={onHover}
      onPick={onPick}
      {...props}
    />,
  );
  return { onHover, onPick };
}

describe("V3ConditionChart", () => {
  test("prints each lane's largest value, with its meaning on hover", () => {
    renderChart();
    expect(screen.getByTestId("condition-chart-max-left").textContent).toBe("2,612");
    expect(screen.getByTestId("condition-chart-max-left").title).toBe("Most rows left on one session in this period.");
    expect(screen.getByTestId("condition-chart-max-alone").textContent).toBe("−61");
    expect(screen.getByTestId("condition-chart-max-alone").title).toBe(
      "Most rows removed by this condition alone on one session in this period.",
    );
  });

  test("a session with no count is a gap in both lanes, never a zero", () => {
    renderChart();
    // Two runs of the left line, split at the uncounted session; four alone bars, none for it.
    expect(screen.getAllByTestId("condition-chart-left")).toHaveLength(2);
    expect(screen.getAllByTestId("condition-chart-alone")).toHaveLength(4);
  });

  test("the page's date is a solid line on its session", () => {
    renderChart();
    // Five columns over 600 px: the fourth session's centre is at 420.
    expect(screen.getByTestId("condition-chart-date").getAttribute("x1")).toBe("420");
  });

  test("counting shows a skeleton; refused shows an outline", () => {
    const { unmount } = render(
      <V3ConditionChart label="c" state="counting" points={null} series={null} date="" hovered={null} readout={false} onHover={jest.fn()} onPick={jest.fn()} />,
    );
    expect(screen.getByTestId("condition-chart").dataset.state).toBe("counting");
    unmount();
    renderChart({ state: "empty" });
    expect(screen.getByTestId("condition-chart").dataset.state).toBe("empty");
    expect(screen.queryByTestId("condition-chart-left")).toBeNull();
  });

  test("after an edit the old chart stays, dimmed", () => {
    renderChart({ state: "stale" });
    expect(screen.getByTestId("condition-chart").className).toContain("opacity-40");
    expect(screen.getAllByTestId("condition-chart-left")).toHaveLength(2);
  });

  test("the readout on the hovered row, the hover line on every row", () => {
    renderChart({ hovered: 1, readout: true });
    expect(screen.getByTestId("condition-chart-readout").textContent).toBe("3 Mar 2026: 2,451 left · −13 alone · 129 unknown");
    expect(screen.getByTestId("condition-chart-hover").getAttribute("x1")).toBe("180");
  });

  test("Left and Right move the line one session; Enter shows that date", () => {
    const { onHover, onPick } = renderChart({ hovered: 1, readout: true });
    const chart = screen.getByTestId("condition-chart");
    fireEvent.keyDown(chart, { key: "ArrowRight" });
    expect(onHover).toHaveBeenLastCalledWith(2, true);
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(onHover).toHaveBeenLastCalledWith(0, true);
    fireEvent.keyDown(chart, { key: "Enter" });
    expect(onPick).toHaveBeenCalledWith("2026-03-03");
  });

  test("the hover readout sits over the top lane when it can't sit beside the counts", () => {
    renderChart({ hovered: 1, readout: true });
    // jsdom lays nothing out: no room beside the counts, so over the chart, never under it.
    const box = screen.getByTestId("condition-chart-readout");
    expect(box.dataset.place).toBe("over");
    expect(box.className).toContain("top-0");
    expect(box.className).not.toContain("top-full");
  });

  test("a tap shows the readout and Show this date; only that button changes the date", () => {
    const { onHover, onPick } = renderChart({ hovered: 1, readout: true });
    const svg = screen.getByTestId("condition-chart").querySelector("svg")!;
    // jsdom has no PointerEvent: the tap's pointer type is set on the event by hand.
    const down = createEvent.pointerDown(svg, { clientX: 0 });
    Object.defineProperty(down, "pointerType", { value: "touch" });
    fireEvent(svg, down);
    fireEvent.click(svg, { clientX: 0 });
    expect(onHover).toHaveBeenLastCalledWith(0, true);
    expect(onPick).not.toHaveBeenCalled();
    expect(screen.getByTestId("condition-chart-readout").dataset.place).toBe("tapped");
    expect(screen.getByRole("button", { name: "Show this date" }).className).toContain("h-11");
    fireEvent.click(screen.getByRole("button", { name: "Show this date" }));
    expect(onPick).toHaveBeenCalledWith("2026-03-03");
  });
});
