import { render, screen } from "@testing-library/react";

import type { StrategyDecisionEvent } from "../../types";
import { StrategyDecisionTimeline } from "./StrategyDecisionTimeline";

const EVENT = {
  event_id: "e1",
  stage: "alpha",
  as_of: "2026-10-14",
  observed_at: "2026-10-14T15:59:00",
  outcome: "Up",
  symbol: "MRNA",
} as unknown as StrategyDecisionEvent;

describe("the decisions note writes dates as the page does (#1003 step 4)", () => {
  it("says no decision was recorded in the window, with its dates in words and no guess why", () => {
    render(<StrategyDecisionTimeline events={[]} startAt="2026-10-14T00:00:00" endAt="2026-11-20" />);
    const note = screen.getByText(/No decisions/);
    expect(note).toHaveTextContent(/^No decisions were recorded for this run from 14 Oct 2026 to 20 Nov 2026\.$/);
  });

  it("names a single day, and says other decisions exist when only the selection is empty", () => {
    render(<StrategyDecisionTimeline events={[EVENT]} asOf="2026-11-02" />);
    expect(screen.getByText(/No decisions/)).toHaveTextContent(
      /^No decisions match this symbol and selection on 2 Nov 2026\. The run recorded other decisions outside it\.$/,
    );
  });

  it("writes each decision's time as a date in words and its clock time", () => {
    render(<StrategyDecisionTimeline events={[EVENT]} startAt="2026-10-01" />);
    expect(screen.getByText("14 Oct 2026, 15:59")).toBeTruthy();
  });
});

describe("the timeline names its version by a badge, never a cut hash (#1004)", () => {
  it("shows the version's badge, or says the version wasn't recorded", () => {
    const { unmount } = render(<StrategyDecisionTimeline events={[]} strategyHash="242584167e4c9a0b" />);
    expect(screen.getByTestId("id-badge-version")).toHaveAttribute("title", "Version id: 242584167e4c9a0b");
    expect(screen.queryByText(/spec 242584167e4c/)).toBeNull();
    unmount();
    render(<StrategyDecisionTimeline events={[]} />);
    expect(screen.getByText("version not recorded")).toBeInTheDocument();
  });
});
