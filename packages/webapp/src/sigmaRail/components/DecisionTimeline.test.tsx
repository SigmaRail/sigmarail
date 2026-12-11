import { render, screen, within } from "@testing-library/react";
import spec from "../../../../sigmarail-spec/src/sigmarail_spec/data/strategy/decision-timeline.json";
import { timelineFor, type DecisionTimeline } from "../lib/decisionTimeline";
import { DecisionTimelineView } from "./DecisionTimeline";

// The Spec's generated timelines (ADR 0101), as the authoring read serves them.
const timelines = (spec as unknown as { timelines: Record<string, DecisionTimeline> }).timelines;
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
    // A cite reads as its record and rule, linked to the records.
    const link = screen.getAllByRole("link", { name: "ADR 0098 rule 3" })[0];
    expect(link).toHaveAttribute("href", expect.stringContaining("docs/adr"));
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
