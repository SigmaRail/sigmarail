import { readFileSync } from "fs";
import { join } from "path";
import { render, screen, within } from "@testing-library/react";
import { timelineFor, type DecisionTimeline } from "../lib/decisionTimeline";
import { DecisionTimelineView } from "./DecisionTimeline";
import type { V3Authoring } from "./strategyV3/v3Document";

const SPEC = join(__dirname, "../../../../sigmarail-spec");
const read = <T,>(path: string): T => JSON.parse(readFileSync(join(SPEC, path), "utf-8")) as T;
// The Spec's generated timelines (ADR 0101), as the authoring read serves them.
const timelines = read<{ timelines: Record<string, DecisionTimeline> }>("src/sigmarail_spec/data/strategy/decision-timeline.json").timelines;
const atClose = timelines.at_close;
const beforeOpen = timelines.before_open;

describe("DecisionTimelineView", () => {
  it("draws each step for the backtest, paper and live from the served timeline", () => {
    render(<DecisionTimelineView timeline={beforeOpen} defaultOpen />);
    const root = screen.getByTestId("decision-timeline");
    expect(within(root).getByText(`Decision timeline: ${beforeOpen.title}`, { exact: false })).toBeInTheDocument();
    for (const step of beforeOpen.steps) {
      const row = screen.getByTestId(`timeline-step-${step.id}`);
      expect(within(row).getByRole("heading", { name: new RegExp(step.title) })).toBeInTheDocument();
    }
    // Live isn't built: every live cell says so, in the served words.
    for (const cell of screen.getAllByTestId("timeline-live")) expect(cell).toHaveTextContent("not available yet");
    // Paper runs this timing: no notice.
    expect(screen.queryByTestId("timeline-paper-unavailable")).toBeNull();
    // The decision step lists the slots in order.
    expect(screen.getByTestId("timeline-step-decision")).toHaveTextContent("Universe → Alpha → Portfolio → Risk → Execution");
  });

  it("names every paper difference with its words and records, and says paper at the close isn't runnable yet", () => {
    render(<DecisionTimelineView timeline={atClose} defaultOpen />);
    const shown = screen.getAllByTestId("timeline-difference").map((li) => li.textContent ?? "");
    for (const difference of atClose.differences) {
      expect(shown.some((text) => text.includes(difference.text))).toBe(true);
    }
    expect(screen.getByTestId("timeline-paper-unavailable")).toHaveTextContent(atClose.paper!.text);
    // A cite reads as its record and rule.
    expect(screen.getAllByText(/ADR 0098 rule 3/).length).toBeGreaterThan(0);
  });

  it("shows the stand-in's #816 measurement under at_close, labelled as a measurement", () => {
    render(<DecisionTimelineView timeline={atClose} defaultOpen />);
    const measurement = within(screen.getByTestId("timeline-step-data")).getByTestId("timeline-measurement");
    const served = atClose.steps.find((s) => s.id === "data")!.measurement!;
    expect(measurement).toHaveTextContent(served.label);
    expect(measurement).toHaveTextContent("#816");
    expect(measurement).toHaveTextContent(served.text);
    // Trading at the open has no stand-in, so no measurement.
    render(<DecisionTimelineView timeline={beforeOpen} defaultOpen />);
    expect(screen.getAllByTestId("timeline-measurement")).toHaveLength(1);
  });

  it("tells each difference in full once, at its own step, and points there from any other", () => {
    render(<DecisionTimelineView timeline={atClose} defaultOpen />);
    const full = screen.getAllByTestId("timeline-difference").map((li) => li.textContent ?? "");
    for (const difference of atClose.differences) {
      expect(full.filter((text) => text.includes(difference.text))).toHaveLength(1);
    }
    // The sale that waits for its stop is told at "Where stops are checked"; "When orders are sent" points there.
    const sent = screen.getByTestId("timeline-step-orders_sent");
    const stopsNumber = atClose.steps.findIndex((s) => s.id === "stops") + 1;
    expect(within(sent).getByTestId("timeline-difference-pointer")).toHaveTextContent(
      `See also: step ${stopsNumber}, ${atClose.steps[stopsNumber - 1]!.title}.`,
    );
    // Each "Differs:" line is one difference, so the lines match the closed line's count.
    const differs = (screen.getByTestId("decision-timeline").textContent ?? "").match(/Differs: /g) ?? [];
    expect(differs).toHaveLength(atClose.differences.length);
    const waits = atClose.differences.find((d) => d.id === "sale_waits_for_stop_change")!;
    expect(within(screen.getByTestId("timeline-step-stops")).getByText(waits.text, { exact: false })).toBeInTheDocument();
  });

  it("defines D and this timing first, gives a difference's plain sentence before its detail, and counts the differences", () => {
    render(<DecisionTimelineView timeline={atClose} defaultOpen />);
    const defs = screen.getByTestId("timeline-definitions");
    expect(defs).toHaveTextContent(atClose.definitions!.session);
    expect(defs).toHaveTextContent(atClose.definitions!.timings!.at_close!);
    expect(defs).not.toHaveTextContent(atClose.definitions!.timings!.before_open!);
    const withSummary = atClose.differences.find((d) => d.summary)!;
    const item = screen.getAllByTestId("timeline-difference").find((li) => li.textContent?.includes(withSummary.summary!))!;
    expect(within(item).getByText("In detail")).toBeInTheDocument();
    expect(item).toHaveTextContent(withSummary.text);
    expect(screen.getByTestId("decision-timeline").querySelector("summary")).toHaveTextContent(
      `${atClose.differences.length} ways paper differs`,
    );
    // Cites are plain text; the records' index is linked once.
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Design records" })).toHaveAttribute("href", expect.stringContaining("docs/adr"));
  });

  it("says how a held sale can end in the served words, not its trace codes", () => {
    render(<DecisionTimelineView timeline={atClose} defaultOpen />);
    const waits = atClose.differences.find((d) => d.outcome_words)!;
    const list = within(screen.getByTestId("timeline-step-stops")).getByTestId("timeline-outcomes");
    for (const code of waits.outcomes!) {
      expect(list).toHaveTextContent(waits.outcome_words![code]!);
      expect(list).not.toHaveTextContent(code);
    }
  });

  it("titles each order row from the order action's served titles", () => {
    const authoring = read<V3Authoring>("tests/fixtures/editing/authoring.json");
    render(<DecisionTimelineView timeline={atClose} authoring={authoring} defaultOpen />);
    const fills = screen.getByTestId("timeline-step-fills");
    expect(within(fills).getByText("Limit order, for the day")).toBeInTheDocument();
    expect(within(fills).getByText("Market order, at the close")).toBeInTheDocument();
    expect(within(fills).queryByText("limit · day")).toBeNull();
  });

  it("draws one row per order type on the fills step", () => {
    render(<DecisionTimelineView timeline={atClose} defaultOpen />);
    const fills = screen.getByTestId("timeline-step-fills");
    for (const row of atClose.steps.find((s) => s.id === "fills")!.orders!) {
      expect(within(fills).getByText(row.order.replace(":", " · "))).toBeInTheDocument();
    }
  });
});

describe("timelineFor", () => {
  it("picks the decide value's timeline, and nothing from an older server or an unknown value", () => {
    expect(timelineFor(timelines, "at_close")).toBe(atClose);
    expect(timelineFor(undefined, "at_close")).toBeNull();
    expect(timelineFor(timelines, "someday")).toBeNull();
    expect(timelineFor(timelines, null)).toBeNull();
  });
});
