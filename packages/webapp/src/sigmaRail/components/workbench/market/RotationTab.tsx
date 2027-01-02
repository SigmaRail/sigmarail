import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import type { RotationRow } from "../../../api/marketData";
import { formatDate, formatNumber, plural } from "../../../lib/format";
import { REDUCED_MOTION, useMediaQuery } from "../../../lib/useMediaQuery";
import { chartRange, positionAt, weeksInZone, ZONE_WORDS, zoneAt, zoneMoves, ZONES, type RotationItem, type RotationLevel, type Zone } from "../../../market/rotation";
import { READINGS_ABOUT, zoneSignal } from "../../../market/signals";
import { useLeaderDays, useRotation } from "../../../market/useMarketData";
import { leadersUnknownOn, rotationLead, signed, zonesKnown } from "../../../market/words";
import { About } from "../../About";
import { DataTable, type GridColumn } from "../../DataTable";
import { Signal } from "../../Signal";
import { CardTitle, Lead, Loaded, NameButton, SessionNote, StateReading, Toggle, fitPhone } from "./parts";
import { RotationChart, type RotationChartHandle } from "./RotationChart";

/** What the Rotation tab shows, kept by the page so another tab can open it on a sector or an industry. */
export type RotationView = {
  level: RotationLevel;
  /** Empty for all of them. */
  sector: string;
  industry: string;
  leadersOnly: boolean;
  picked: string | null;
  /** Weeks before the latest one. */
  back: number;
  /** Weeks of path behind a point. */
  trail: number;
};
export const ROTATION_START: RotationView = { level: "sector", sector: "", industry: "", leadersOnly: false, picked: null, back: 0, trail: 5 };

const LEVELS = [["sector", "Sectors"], ["industry", "Industries"], ["stock", "Stocks"]] as const;
const TRAILS = [0, 3, 5, 10];
const MS_A_WEEK = 650;
const MOST_ROWS = 200;
const MOST_MOVES = 14;
const SELECT = "h-10 min-w-0 max-w-full rounded-md border border-line bg-surface px-2 text-[12px] text-ink sm:h-8 sm:max-w-[13rem]";

const unique = (names: Array<string | null>) => [...new Set(names.filter((name): name is string => name !== null))].sort((a, b) => a.localeCompare(b));

/** The rows the pickers leave. */
function shown(rows: RotationRow[], view: RotationView): RotationRow[] {
  return rows.filter(
    (row) =>
      (view.level === "sector" || !view.sector || row.sector === view.sector) &&
      (view.level !== "stock" || ((!view.industry || row.industry === view.industry) && (!view.leadersOnly || row.stock?.leaderState != null))),
  );
}

const ZoneCell = ({ item, week }: { item: RotationItem; week: number }) => {
  const zone = zoneAt(item, week);
  return <Signal tone={zoneSignal(zone)}>{zone ?? undefined}</Signal>;
};

const RotationTable = memo(function RotationTable({ items, week, date, picked, none, onPick }: { items: RotationRow[]; week: number; date: string; none: string | null; picked: string | null; onPick: (key: string) => void }) {
  const placed = useMemo(
    () => items.filter((item) => positionAt(item, week)).sort((a, b) => b.strength[week]! - a.strength[week]!),
    [items, week],
  );
  const without = items.length - placed.length;
  const columns: GridColumn<RotationRow>[] = [
    {
      id: "name",
      label: "Name",
      always: true,
      accessor: (row) => row.label,
      cell: (row) => (
        <NameButton pressed={row.key === picked} onClick={() => onPick(row.key)}>
          {row.label}
          {row.ticker ? <span className="ml-1.5 hidden font-normal text-ink-muted sm:inline">{row.name}</span> : null}
        </NameButton>
      ),
    },
    { id: "zone", label: "Zone", accessor: (row) => zoneAt(row, week), cell: (row) => <ZoneCell item={row} week={week} /> },
    {
      id: "before",
      label: "Week before",
      accessor: (row) => zoneAt(row, week - 1),
      cell: (row) => <span className="text-ink-muted">{zoneAt(row, week - 1) ?? "Unknown"}</span>,
      headerClass: "hidden sm:table-cell",
      cellClass: "hidden sm:table-cell",
    },
    { id: "strength", label: "Strength", align: "right", accessor: (row) => row.strength[week], cell: (row) => `${signed(row.strength[week])}%` },
    { id: "change", label: "Two-week change, points", align: "right", accessor: (row) => row.change[week], cell: (row) => signed(row.change[week]) },
  ];
  return (
    <Card data-testid="rotation-table" className="p-0 shadow-none">
      <CardTitle title="The same figures in a table" note={`Week to ${formatDate(date)}`} />
      <div className={placed.length > 15 ? "flex h-[28rem] flex-col" : ""}>
        <DataTable
          rows={placed.slice(0, MOST_ROWS)}
          columns={fitPhone(columns)}
          viewId="market-rotation"
          getRowId={(row) => row.key}
          onRowClick={(row) => onPick(row.key)}
          rowHighlight={(row) => row.key === picked}
          height={placed.length > 15 ? "fill" : "natural"}
          showColumnToggle={false}
          showDensityToggle={false}
          persistColumns={false}
          enableSorting={false}
          emptyLabel={none ?? "Nothing here has figures for this week."}
        />
      </div>
      {placed.length > MOST_ROWS ? (
        <p className="px-3 py-1.5 text-[11px] text-ink-muted">
          The strongest {MOST_ROWS} of {formatNumber(placed.length)}. Choose a sector or industry to see the rest.
        </p>
      ) : null}
      {without > 0 && placed.length > 0 ? (
        <p data-testid="rotation-without" className="px-3 py-1.5 text-[11px] text-ink-muted">
          {formatNumber(without)} of {formatNumber(items.length)} {without === 1 ? "has" : "have"} no figures for this week and {without === 1 ? "is" : "are"} left out.
        </p>
      ) : null}
    </Card>
  );
});

function Selected({ item, week, level, onOpen }: { item: RotationItem; week: number; level: RotationLevel; onOpen: (level: RotationLevel) => void }) {
  const zone = zoneAt(item, week);
  const at = positionAt(item, week);
  const run = weeksInZone(item, week);
  return (
    <Card data-testid="rotation-selected" className="space-y-1.5 px-3 py-2 text-[12px] shadow-none">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[13px] font-semibold text-heading">{item.ticker ? `${item.ticker}, ${item.name}` : item.name}</h3>
        <Signal tone={zoneSignal(zone)}>{zone ?? undefined}</Signal>
      </div>
      {zone && at && run ? (
        <p>
          {zone} for {run.atLeast ? "at least " : ""}
          {plural(run.weeks, "week")}. {ZONE_WORDS[zone]}. Strength {signed(at.strength)}%, {signed(at.change)} points over two weeks.
        </p>
      ) : (
        <p>Its figures for this week are unknown.</p>
      )}
      {level === "stock" ? null : (
        <div className="flex flex-wrap gap-2">
          {level === "sector" ? (
            <Button type="button" size="sm" variant="outline" onClick={() => onOpen("industry")}>
              Its industries
            </Button>
          ) : null}
          <Button type="button" size="sm" variant="outline" onClick={() => onOpen("stock")}>
            Its stocks
          </Button>
        </div>
      )}
    </Card>
  );
}

const Moves = memo(function Moves({ items, week, picked, none, onPick }: { items: RotationItem[]; week: number; picked: string | null; none: string | null; onPick: (key: string) => void }) {
  const moves = useMemo(() => zoneMoves(items, week), [items, week]);
  const compared = useMemo(() => zonesKnown(items, week - 1, week), [items, week]);
  return (
    <Card data-testid="rotation-moves" className="p-0 shadow-none">
      <CardTitle title="Changed zone that week" note={compared ? `${formatNumber(moves.length)} of ${formatNumber(compared)}` : null} />
      {compared ? null : <p className="px-3 py-2 text-[12px] text-ink-muted">{none ?? "Unknown: nothing here has figures for this week and the week before."}</p>}
      <div className="max-h-[24rem] divide-y overflow-y-auto">
        {(compared ? ZONES : []).map((zone) => {
          const into = moves.filter((move) => move.to === zone);
          return (
            <section key={zone} className="px-3 py-2 text-[12px]">
              <h4 className="flex items-center gap-1.5 font-semibold">
                <Signal tone={zoneSignal(zone)}>Into {zone}</Signal>
                <span className="font-normal text-ink-muted">{into.length}</span>
              </h4>
              {into.length === 0 ? <p className="text-ink-muted">None.</p> : null}
              <ul>
                {into.slice(0, MOST_MOVES).map(({ item, from }) => (
                  <li key={item.key} className="py-0.5">
                    <NameButton pressed={item.key === picked} onClick={() => onPick(item.key)}>
                      {item.label}
                    </NameButton>{" "}
                    <span className="text-ink-muted">from {from}</span>
                  </li>
                ))}
              </ul>
              {into.length > MOST_MOVES ? <p className="text-ink-muted">and {into.length - MOST_MOVES} more, in the table</p> : null}
            </section>
          );
        })}
      </div>
    </Card>
  );
});

type RotationProps = {
  rows: RotationRow[];
  sessions: string[];
  asOf: string;
  view: RotationView;
  onView: (view: RotationView) => void;
  /** Weeks before the latest one under the slider while playing, or null; the table waits for the end. */
  passing: number | null;
  onPassing: (back: number | null) => void;
};

function Rotation({ rows, sessions, asOf, view, onView, passing, onPassing }: RotationProps) {
  const last = sessions.length - 1;
  const first = Math.min(1, last);
  const settled = Math.max(first, last - view.back);
  const playing = passing !== null;
  const week = playing ? last - passing : settled;
  const position = useRef(settled);
  const chart = useRef<RotationChartHandle>(null);
  const reduced = useMediaQuery(REDUCED_MOTION);

  const items = useMemo(() => shown(rows, view), [rows, view]);
  const selected = items.find((item) => item.key === view.picked) ?? null;
  const picked = selected?.key ?? null;
  const range = useMemo(() => chartRange(items, view.level, selected), [items, view.level, selected]);
  // A chosen sector or industry stays in its list when this session has none of it, so what filters the chart is always shown.
  const sectors = useMemo(() => unique([...rows.map((row) => row.sector), view.sector || null]), [rows, view.sector]);
  const industries = useMemo(
    () => unique([...rows.filter((row) => !view.sector || row.sector === view.sector).map((row) => row.industry), view.industry || null]),
    [rows, view.sector, view.industry],
  );
  const filter = view.industry || view.sector;
  const nothingIn = filter && shown(rows, { ...view, leadersOnly: false }).length === 0 ? filter : null;
  const leaderDays = useLeaderDays(asOf);
  const leadersTold = rows.some((row) => row.stock?.leaderState != null) || leadersUnknownOn(leaderDays.data ?? [], [sessions[last]]) === null;
  /** Why "Leaders only" leaves nothing: none match, or who leads isn't known. */
  const noLeaders =
    view.leadersOnly && !nothingIn && items.length === 0 && !leaderDays.isPending
      ? leadersTold
        ? "No leaders match these choices."
        : `Which stocks lead on ${formatDate(sessions[last])} is unknown.`
      : null;

  /** Industries stored without a sector because their stocks sit in several; choosing a sector leaves them out. */
  const spanning = view.level === "industry" && view.sector ? rows.filter((row) => row.sector === null).length : 0;

  /** Changes the view; a chart that was playing stops at the week it had reached. */
  const change = (patch: Partial<RotationView>) => {
    onPassing(null);
    onView({ ...view, back: last - week, ...patch });
  };
  const latest = useRef({ view, onView });
  latest.current = { view, onView };
  const pick = useMemo(
    () => (key: string | null) => {
      const now = latest.current;
      now.onView({ ...now.view, picked: key === now.view.picked ? null : key });
    },
    [],
  );

  useEffect(() => {
    if (!playing) return;
    let frame = 0;
    let before: number | null = null;
    const step = (time: number) => {
      if (before !== null) position.current = Math.min(last, position.current + (time - before) / MS_A_WEEK);
      before = time;
      // With reduced motion the points step from week to week instead of gliding.
      chart.current?.draw(reduced ? Math.floor(position.current) : position.current);
      onPassing(last - (reduced ? Math.floor(position.current) : Math.round(position.current)));
      if (position.current < last) {
        frame = requestAnimationFrame(step);
        return;
      }
      onPassing(null);
      latest.current.onView({ ...latest.current.view, back: 0 });
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, last, reduced, onPassing]);

  // Leaving the chart stops it.
  useEffect(() => () => onPassing(null), [onPassing]);

  // At rest the chart sits exactly on the week, wherever between two it was paused.
  useEffect(() => {
    if (!playing) chart.current?.draw(settled);
  }, [playing, settled]);

  const play = () => {
    if (playing) {
      change({});
      return;
    }
    position.current = settled >= last ? first : settled;
    onPassing(last - position.current);
  };

  const open = (level: RotationLevel) => {
    if (!selected) return;
    if (view.level === "sector") change({ level, sector: selected.name, industry: "", leadersOnly: false, picked: null });
    else change({ level, sector: selected.sector ?? "", industry: selected.name, leadersOnly: false, picked: null });
  };

  return (
    <>
      <div className="grid items-start gap-2 [@container_market_(min-width:800px)]:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
        <Card className="min-w-0 p-0 shadow-none">
          <div className="flex flex-wrap items-center gap-2 border-b px-3 py-1.5">
            <Toggle label="Shown" value={view.level} options={LEVELS} onChange={(level) => change({ level, sector: "", industry: "", leadersOnly: false, picked: null })} />
            {view.level === "sector" ? null : (
              <select aria-label="Sector" className={SELECT} value={view.sector} onChange={(event) => change({ sector: event.target.value, industry: "", picked: null })}>
                <option value="">All sectors</option>
                {sectors.map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            )}
            {view.level === "stock" ? (
              <>
                <select aria-label="Industry" className={SELECT} value={view.industry} onChange={(event) => change({ industry: event.target.value, picked: null })}>
                  <option value="">All industries</option>
                  {industries.map((name) => (
                    <option key={name}>{name}</option>
                  ))}
                </select>
                <label className="flex min-h-10 items-center gap-1.5 text-[12px] text-ink-muted sm:min-h-8">
                  <input type="checkbox" checked={view.leadersOnly} onChange={(event) => change({ leadersOnly: event.target.checked, picked: null })} />
                  Leaders only
                </label>
              </>
            ) : null}
          </div>
          {nothingIn ? (
            <p data-testid="rotation-filter-empty" className="px-3 pt-2 text-[12px] text-ink-muted">
              No {view.level === "stock" ? "stocks" : "industries"} in {nothingIn} can be shown for this session.
              {view.level === "stock" ? null : " Industries with fewer than 5 stocks are left out."}
            </p>
          ) : null}
          <RotationChart ref={chart} items={items} level={view.level} week={settled} range={range} trail={view.trail} picked={picked} onPick={pick} />
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-[12px]">
            <Button type="button" size="sm" variant="secondary" disabled={last <= first} onClick={play}>
              {playing ? "Pause" : "Play"}
            </Button>
            <input
              type="range"
              min={first}
              max={last}
              step={1}
              value={week}
              disabled={last <= first}
              aria-label="Week"
              aria-valuetext={`Week to ${formatDate(sessions[week])}`}
              onChange={(event) => change({ back: last - Number(event.target.value) })}
              className="h-10 min-w-[8rem] flex-1 sm:h-8"
            />
            <span data-testid="rotation-week" className="whitespace-nowrap tabular-nums">
              Week to {formatDate(sessions[week])}
            </span>
            <label className="flex items-center gap-1.5 text-ink-muted">
              Trail
              <select aria-label="Trail length" className={SELECT} value={view.trail} onChange={(event) => change({ trail: Number(event.target.value) })}>
                {TRAILS.map((weeks) => (
                  <option key={weeks} value={weeks}>
                    {weeks === 0 ? "Off" : `${weeks} weeks`}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {spanning > 0 ? (
            <p data-testid="rotation-spanning" className="px-3 pb-2 text-[11px] text-ink-muted">
              {plural(spanning, "industry", "industries")} with stocks in more than one sector {spanning === 1 ? "is" : "are"} shown only under All sectors.
            </p>
          ) : null}
          <p className="px-3 pb-2 text-[11px] text-ink-muted">
            Across is strength: the 5-session average of its running return against the average stock, as a percentage above or below its own 50-session average. Up is the
            change in strength over 10 sessions, in points. A hollow dot sits beyond the edge. &quot;Close to the line&quot; means within 0.3 of changing zone. Group averages count no single day&apos;s move as more than 30%.
          </p>
        </Card>
        <div className="min-w-0 space-y-2">
          {selected ? <Selected item={selected} week={week} level={view.level} onOpen={open} /> : null}
          <Moves items={items} week={week} picked={picked} none={noLeaders} onPick={pick} />
        </div>
      </div>
      <RotationTable items={items} week={settled} date={sessions[settled]} picked={picked} none={noLeaders} onPick={pick} />
    </>
  );
}

/** The zones in the order a group usually passes through them. */
const KEY_ORDER: readonly Zone[] = ["Improving", "Leading", "Weakening", "Lagging"];
const LEVEL_WORDS: Record<RotationLevel, string> = { sector: "sectors'", industry: "industries'", stock: "stocks'" };
const nothing = (answer: { rows: unknown[]; sessions: unknown[] }, asOf: string) =>
  answer.rows.length === 0 || answer.sessions.length === 0 ? `No rotation figures are stored on or before ${formatDate(asOf)}.` : null;

export function RotationTab({ asOf, view, onView }: { asOf: string; view: RotationView; onView: (view: RotationView) => void }) {
  const sectors = useRotation(asOf, "sector");
  const current = useRotation(asOf, view.level);
  const [passing, setPassing] = useState<number | null>(null);
  const back = passing ?? view.back;
  const stands = sectors.data;
  const last = (stands?.sessions.length ?? 0) - 1;
  const first = Math.min(1, last);
  /** The headline for each week the slider reaches, the first of them first. */
  const leads = useMemo(
    () => (stands?.sessions ?? []).slice(first).map((date, i) => rotationLead(stands!.rows, first + i, first + i < last ? formatDate(date) : undefined)),
    [stands, first, last],
  );
  const longest = leads.reduce((a, b) => (b.length > a.length ? b : a), "");
  return (
    <>
      <Loaded query={sectors} what="the sectors' rotation" empty={(answer) => nothing(answer, asOf)}>
        {(answer) => (
          <>
            <SessionNote asOf={asOf} read={answer.sessions[answer.sessions.length - 1]} testId="rotation-session-note" />
            <Lead title={leads[Math.max(0, leads.length - 1 - back)]} room={longest}>
              <p className="text-[12px] text-ink-muted">
                Groups usually move clockwise: Improving, Leading, Weakening, Lagging. Choose one to follow its path, then open its industries and stocks.
              </p>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                <ul data-testid="zone-key" aria-label="What each zone favors" className="flex flex-wrap gap-x-4 gap-y-1">
                  {KEY_ORDER.map((zone) => (
                    <li key={zone}>
                      <StateReading tone={zoneSignal(zone)} name={zone} />
                    </li>
                  ))}
                </ul>
                <About what="these readings">{READINGS_ABOUT}</About>
              </div>
            </Lead>
          </>
        )}
      </Loaded>
      {view.level === "sector" && !sectors.data ? null : (
        <Loaded query={current} what={`the ${LEVEL_WORDS[view.level]} rotation`} empty={(answer) => (view.level === "sector" ? null : nothing(answer, asOf))}>
          {(answer) => (answer.sessions.length ? <Rotation rows={answer.rows} sessions={answer.sessions} asOf={asOf} view={view} onView={onView} passing={passing} onPassing={setPassing} /> : null)}
        </Loaded>
      )}
    </>
  );
}
