import { MemoryRouter } from "react-router-dom";
import { ApiError } from "../../api/httpErrors";
import "../../index.css";
import { PanelState, UpdatingBadge, type PanelSize, type PanelStatus } from "../PanelState";

/*
 * One panel's four states at three sizes (#1000): loading, failed, empty and refused, each as a
 * whole panel, on one line and as a table row. The refusal's words stand in for a served sentence.
 */

const STATES: { name: string; status: PanelStatus }[] = [
  { name: "Loading", status: { kind: "loading", what: "backtests", waitingOn: "the server to read the run list", onRetry: () => {} } },
  {
    name: "Failed",
    status: { kind: "failed", what: "backtests", error: new ApiError("The server took too long to answer.", 504, null), onRetry: () => {} },
  },
  { name: "Empty", status: { kind: "empty", text: "No backtests yet.", next: { label: "Run one from Strategies", onClick: () => {} } } },
  {
    name: "Refused",
    status: {
      kind: "refused",
      code: "query_time_limit",
      message: "This screen took longer than 30 seconds to run.",
      next: "Add a filter that narrows it, then run it again.",
    },
  },
  {
    name: "Waits",
    status: { kind: "waits", message: "These rows can't load until the problem with looking back over past sessions is fixed." },
  },
];

function Grid({ size }: { size: PanelSize }) {
  return (
    <MemoryRouter>
      <div className="grid gap-4 bg-surface p-4 text-ink" style={{ gridTemplateColumns: size === "inline" ? "1fr" : "repeat(2, minmax(0, 1fr))" }}>
        {STATES.map(({ name, status }) => (
          <section key={name} className="flex min-h-[180px] flex-col rounded border border-line bg-surface-raised">
            <h3 className="border-b border-line px-3 py-1.5 text-[11px] font-semibold text-ink-muted">{name}</h3>
            <div className={size === "inline" ? "px-3 py-2" : "flex flex-1 flex-col"}>
              <PanelState {...({ status, size } as Parameters<typeof PanelState>[0])} />
            </div>
          </section>
        ))}
      </div>
    </MemoryRouter>
  );
}

export default { title: "SigmaRail/Panel state (#1000)" };

export const WholePanel = () => <Grid size="panel" />;
export const OneLine = () => <Grid size="inline" />;
export const TableRow = () => <Grid size="row" />;
export const Updating = () => (
  <div className="bg-surface p-4">
    <UpdatingBadge active />
  </div>
);
