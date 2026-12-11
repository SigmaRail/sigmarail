import spec from "../../../../../sigmarail-spec/src/sigmarail_spec/data/strategy/decision-timeline.json";
import authoringJson from "../../../../../sigmarail-spec/tests/fixtures/editing/authoring.json";
import "../../index.css";
import type { DecisionTimeline } from "../../lib/decisionTimeline";
import { DecisionTimelineView } from "../DecisionTimeline";
import type { V3Authoring } from "../strategyV3/v3Document";

const authoring = authoringJson as unknown as V3Authoring;

/* The Spec's generated decision timelines (ADR 0101, #946), as the authoring read serves them. */
const timelines = (spec as unknown as { timelines: Record<string, DecisionTimeline> }).timelines;

export default { title: "SigmaRail/Decision timeline (#946)" };

export const AtTheClose = () => (
  <div className="max-w-5xl bg-background p-4 text-ink">
    <DecisionTimelineView timeline={timelines.at_close} authoring={authoring} defaultOpen />
  </div>
);
AtTheClose.storyName = "Trade at the close";

export const AtTheOpen = () => (
  <div className="max-w-5xl bg-background p-4 text-ink">
    <DecisionTimelineView timeline={timelines.before_open} authoring={authoring} defaultOpen />
  </div>
);
AtTheOpen.storyName = "Trade at the open";

export const Closed = () => (
  <div className="max-w-5xl bg-background p-4 text-ink">
    <DecisionTimelineView timeline={timelines.at_close} authoring={authoring} />
  </div>
);
Closed.storyName = "Closed (as it first shows)";
