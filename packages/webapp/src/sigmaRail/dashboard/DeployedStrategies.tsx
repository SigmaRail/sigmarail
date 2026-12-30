/**
 * The Dashboard's deployed strategies (issue 1654): one row each, with what is stored about it.
 * A figure nothing stores yet has no column, so no cell says it is missing.
 */

import { useId, useMemo, useRef, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { alertWords, startingCashWords, type PaperDeployment } from "../api/paperDeployments";
import { AboutButton } from "../components/About";
import { DataTable, type GridColumn } from "../components/DataTable";
import { DeploymentRow } from "../components/PromotePanel";
import { formatDate } from "../lib/format";
import { usePrivate } from "../lib/privacy";
import { keyOf } from "./accountsView";
import { columnsThatFit, roomAt, type Drop, type Room } from "./columnsByWidth";
import { Part, Said, TABLE, UNKNOWN_CELL } from "./parts";
import { alertsWords } from "./performance";

export const STARTING_CASH_ABOUT = "The cash stated when the strategy was deployed, not what it holds now.";
export const FACTS_CHECKING = "Checking its sessions and alerts…";
export const FACTS_FAILED = "Its sessions and alerts couldn't be loaded. Reload the page to try again.";
export const ALERTS_INCOMPLETE = "Alerts couldn't be loaded for every deployment, so this list may be incomplete. Reload the page to try again.";
export const NOT_RECORDED = "Strategy not recorded";

/** What a deployment's own record says of its sessions, positions and alerts. */
export type StrategyFacts =
  | { kind: "checking" }
  | { kind: "failed" }
  | {
      kind: "known";
      /** The newest session it decided or skipped; null when it has none. */
      last_session: string | null;
      /** Whether that session was skipped. */
      last_skipped: boolean;
      /** False when the record couldn't be read, so no session or alert in it is known. */
      record_read: boolean;
      /** Null when the engine has not reported. */
      open_positions: number | null;
      /** How many alerts the opened view lists, and how many of them need the person; null when the record couldn't be read. */
      alerts: { count: number; needing: number } | null;
    };

/** The facts in a deployment's record as it was read. */
export function factsOf(record: PaperDeployment | undefined, failed: boolean): StrategyFacts {
  if (!record) return failed ? { kind: "failed" } : { kind: "checking" };
  const read = record.paper_record !== "unavailable";
  const alerts = record.alerts ?? [];
  return {
    kind: "known",
    last_session: record.sessions?.[0]?.session ?? null,
    last_skipped: Boolean(record.sessions?.[0]?.skipped),
    record_read: read,
    open_positions: record.open_positions ?? null,
    alerts: read ? { count: alerts.length, needing: alerts.filter((alert) => alertWords(alert).act).length } : null,
  };
}

export type StrategyRow = { deployment: PaperDeployment; name: string | undefined; facts: StrategyFacts };

/** The columns left out as the table narrows: first when it started, then its starting cash, then its positions. */
export const STRATEGY_DROPS: Drop[] = [
  { id: "started", below: 900 },
  { id: "cash", below: 760 },
  { id: "positions", below: 620 },
];

/**
 * The room the strategy's name has. The name is never cut short: in a narrow table its column
 * keeps a fixed width and the name wraps, so the other columns keep theirs; from 1100 pixels the
 * column has a least width only, and the table gives the name what the other columns leave, so
 * it stays on one line.
 */
export const NAME_NARROW = "w-36 min-w-0 font-sans sm:w-64";
export const NAME_ROOM: Room[] = [{ from: 1100, className: "min-w-64 font-sans" }];

/** A time as its day in the viewer's zone, or a session's own day. */
const dayOf = (value: string | null | undefined) => {
  if (!value) return UNKNOWN_CELL;
  return /^\d{4}-\d{2}-\d{2}$/.test(value) ? formatDate(value) : formatDate(new Date(value));
};

/** A cell read from the deployment's record: empty while it is read, Unknown when it couldn't be. */
const fact = (row: StrategyRow, words: (facts: Extract<StrategyFacts, { kind: "known" }>) => string) =>
  row.facts.kind === "known" ? words(row.facts) : row.facts.kind === "failed" ? UNKNOWN_CELL : "";

function strategyColumns(stopped: boolean, onOpen: (id: string) => void, cashAbout: GridColumn<StrategyRow>["icon"], nameRoom: string): GridColumn<StrategyRow>[] {
  return [
    {
      id: "strategy",
      label: "Strategy",
      accessor: (row) => row.deployment.deployment_id,
      always: true,
      cell: (row) => (
        // The button opens the row itself, so its press is not also the row's.
        <div data-open-key={keyOf("deployment", row.deployment.deployment_id)} className={nameRoom} onClick={(event) => event.stopPropagation()}>
          <DeploymentRow deployment={row.deployment} name={row.name} selected={false} wrapName onSelect={() => onOpen(row.deployment.deployment_id)} />
          {row.facts.kind === "known" ? null : (
            <p data-testid="deployment-facts" className="max-w-64 whitespace-normal px-3 pb-2 text-[10px] text-ink-muted">
              {row.facts.kind === "failed" ? FACTS_FAILED : FACTS_CHECKING}
            </p>
          )}
        </div>
      ),
    },
    stopped
      ? { id: "started", label: "Stopped", accessor: (row) => row.deployment.stopped_at, cell: (row) => dayOf(row.deployment.stopped_at) }
      : { id: "started", label: "Started", accessor: (row) => row.deployment.created_at, cell: (row) => dayOf(row.deployment.created_at) },
    {
      id: "cash",
      label: "Starting cash",
      icon: cashAbout,
      accessor: (row) => row.deployment.starting_cash,
      align: "right",
      cell: (row) => (row.deployment.starting_cash == null ? UNKNOWN_CELL : startingCashWords(row.deployment.starting_cash)),
    },
    {
      id: "last",
      label: "Last session",
      accessor: (row) => (row.facts.kind === "known" ? row.facts.last_session : null),
      // A record that was read and holds no session has none; one that couldn't be read is unknown.
      cell: (row) => fact(row, (facts) => (facts.last_session ? `${dayOf(facts.last_session)}${facts.last_skipped ? ", skipped" : ""}` : facts.record_read ? "No session yet" : UNKNOWN_CELL)),
    },
    {
      id: "positions",
      label: "Positions",
      accessor: (row) => (row.facts.kind === "known" ? row.facts.open_positions : null),
      align: "right",
      cell: (row) => fact(row, (facts) => (facts.open_positions === null ? UNKNOWN_CELL : String(facts.open_positions))),
    },
    {
      id: "alerts",
      label: "Alerts",
      accessor: (row) => (row.facts.kind === "known" ? (row.facts.alerts?.count ?? null) : null),
      cell: (row) => fact(row, (facts) => (facts.alerts === null ? UNKNOWN_CELL : alertsWords(facts.alerts.count, facts.alerts.needing))),
    },
  ];
}

/** The strategies as rows. `width` is the room the table has; a press anywhere on a row opens it. */
export function StrategyTable({ rows, stopped = false, width, onOpen, viewId }: { rows: StrategyRow[]; stopped?: boolean; width: number | null; onOpen: (deploymentId: string) => void; viewId: string }) {
  const [about, setAbout] = useState(false);
  const aboutId = useId();
  const open = useRef(onOpen);
  open.current = onOpen;
  // Private changes what the Starting cash cells read, so the columns are made again when it changes.
  const hidden = usePrivate();
  // The same columns from one render to the next, so the table keeps its cells and what is in them.
  const columns = useMemo(() => {
    const cashAbout = <AboutButton what="Starting cash" open={about} controls={aboutId} onToggle={() => setAbout((was) => !was)} />;
    const all = strategyColumns(stopped, (id) => open.current(id), cashAbout, roomAt(width, NAME_ROOM, NAME_NARROW));
    return columnsThatFit(all, width, STRATEGY_DROPS);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stopped, width, hidden, about, aboutId]);
  const cashShown = columns.some((column) => column.id === "cash");
  return (
    <>
      {about && cashShown ? (
        <p id={aboutId} data-testid="about-text" className="border-b px-3 py-1 text-[11px] text-ink-muted">
          {STARTING_CASH_ABOUT}
        </p>
      ) : null}
      <DataTable rows={rows} columns={columns} viewId={viewId} getRowId={(row) => row.deployment.deployment_id} onRowClick={(row) => onOpen(row.deployment.deployment_id)} {...TABLE} />
    </>
  );
}

const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

/** One deployment's record as the page read it. */
export type RecordRead = { deployment: PaperDeployment; name: string | undefined; record: PaperDeployment | undefined; failed: boolean };

/**
 * The alerts that need a person, across the deployments, each from its deployment's own record.
 * Drawn only when at least one does, or when one is known to and its record couldn't be read.
 */
export function NeedsYou({ records, onOpen }: { records: RecordRead[]; onOpen: (deploymentId: string) => void }) {
  const items = records.flatMap(({ deployment, name, record }) =>
    (record?.alerts ?? [])
      .map((alert) => alertWords(alert))
      .filter((words) => words.act)
      .map((words, n) => ({ key: `${deployment.deployment_id}-${n}`, deploymentId: deployment.deployment_id, text: `${name ?? NOT_RECORDED}: ${sentence(words.what)}` })),
  );
  const failed = records.some((read) => read.failed);
  if (items.length === 0) return null;
  return (
    <Part title="Needs you" testId="dashboard-needs-you">
      <ul>
        {items.map((item) => (
          <li key={item.key} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-b px-3 py-1 last:border-b-0">
            <span className="min-w-0 text-[12px] text-ink">{item.text}</span>
            <Button type="button" size="sm" variant="outline" className="h-10 sm:h-7" onClick={() => onOpen(item.deploymentId)}>
              Open
            </Button>
          </li>
        ))}
      </ul>
      {failed ? (
        <p className="border-t px-3 py-1 text-[12px]">
          <Said>{ALERTS_INCOMPLETE}</Said>
        </p>
      ) : null}
    </Part>
  );
}
