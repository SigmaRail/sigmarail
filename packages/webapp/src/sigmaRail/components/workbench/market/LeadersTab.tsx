import { useMemo, useState } from "react";
import { Card } from "@sb/webapp-core/components/ui/card";
import type { LeaderDay, RotationRow } from "../../../api/marketData";
import { formatDate, formatNumber, formatPercent, plural } from "../../../lib/format";
import { zoneAt } from "../../../market/rotation";
import { leaderSignal, shareSignal, THRESHOLDS, zoneSignal, type LeaderState } from "../../../market/signals";
import { useLeaderDays, useLeaderStocks, useRotation } from "../../../market/useMarketData";
import { ago, leaderChanges, leadersLead, TWO_WEEKS } from "../../../market/words";
import { DataTable, type GridColumn } from "../../DataTable";
import { Signal } from "../../Signal";
import { TickerLink } from "../../TickerLink";
import { CardTitle, Change, Lead, Loaded, NameButton, Reading, SessionNote, fitPhone } from "./parts";
import type { RotationView } from "./RotationTab";
import { LINE, SeriesChart } from "./SeriesChart";

const STATES: ReadonlyArray<{ id: LeaderState; label: string; means: string }> = [
  { id: "below_sma50d", label: "Below the 50-day average", means: "Closed under its 50-day average" },
  { id: "near_ema21d", label: "Near the 21-day average", means: "Within 1 average daily range of it, or under it" },
  { id: "trending", label: "Trending above it", means: "1 to 3 average daily ranges above it" },
  { id: "extended", label: "Extended", means: "More than 3 average daily ranges above it" },
];
const CHART_SESSIONS = 90;
const MOST_INDUSTRIES = 25;
const NARROW = { headerClass: "hidden sm:table-cell", cellClass: "hidden sm:table-cell" };

function States({ now, before, state, onState }: { now: LeaderDay; before: LeaderDay | undefined; state: LeaderState | null; onState: (state: LeaderState | null) => void }) {
  return (
    <div>
      <div data-testid="leader-states" className="grid grid-cols-2 gap-2 xl:grid-cols-4" role="group" aria-label="Show the leaders that are">
        {STATES.map(({ id, label, means }) => (
          <Card key={id} className={`min-w-0 p-0 shadow-none ${state === id ? "border-ink bg-surface-sunk" : ""}`}>
            <button type="button" aria-pressed={state === id} onClick={() => onState(state === id ? null : id)} className="flex h-full w-full flex-col items-start px-3 py-2 text-left text-[12px]">
              <span className="block text-xl font-semibold tabular-nums text-ink">{now[id] === null ? "Unknown" : formatNumber(now[id])}</span>
              <Signal tone={leaderSignal(id)}>{label}</Signal>
              <span className="block text-[11px] text-ink-muted">
                {means}. Two weeks ago: {before?.[id] == null ? "unknown" : formatNumber(before[id])}
              </span>
            </button>
          </Card>
        ))}
      </div>
      <p className="px-1 pt-1 text-[11px] text-ink-muted">{THRESHOLDS.leader}</p>
    </div>
  );
}

type IndustryRow = { name: string; sector: string | null; stocks: number; leaders: number } & Record<LeaderState, number>;

/** The leaders counted by industry, the most first. A stock with no stored industry is in none. */
function byIndustry(rows: RotationRow[]): IndustryRow[] {
  const found = new Map<string, IndustryRow>();
  for (const row of rows) {
    if (row.industry === null) continue;
    let industry = found.get(row.industry);
    if (!industry) {
      industry = { name: row.industry, sector: row.sector, stocks: 0, leaders: 0, below_sma50d: 0, near_ema21d: 0, trending: 0, extended: 0 };
      found.set(row.industry, industry);
    }
    industry.stocks += 1;
    const state = row.stock?.leaderState;
    if (state) {
      industry.leaders += 1;
      industry[state] += 1;
    }
  }
  return [...found.values()].filter((industry) => industry.leaders > 0).sort((a, b) => b.leaders - a.leaders || a.name.localeCompare(b.name));
}

const count = (id: LeaderState, label: string, extra = {}): GridColumn<IndustryRow> => ({ id, label, align: "right", accessor: (row) => row[id], ...extra });

function ByIndustry({ rows, onRotation }: { rows: RotationRow[]; onRotation: (view: Partial<RotationView>) => void }) {
  const industries = useMemo(() => byIndustry(rows), [rows]);
  // The sector is left open: an industry's stocks can sit in more than one.
  const open = (row: IndustryRow) => onRotation({ level: "stock", sector: "", industry: row.name, leadersOnly: true });
  const columns: GridColumn<IndustryRow>[] = [
    { id: "name", label: "Industry", always: true, accessor: (row) => row.name, cell: (row) => <NameButton onClick={() => open(row)}>{row.name}</NameButton> },
    { id: "leaders", label: "Leaders", align: "right", accessor: (row) => row.leaders },
    { id: "stocks", label: "Of its stocks", align: "right", accessor: (row) => row.stocks, ...NARROW },
    count("near_ema21d", "Near 21-day"),
    count("extended", "Extended", NARROW),
    count("below_sma50d", "Below 50-day"),
  ];
  return (
    <Card data-testid="leader-industries" className="min-w-0 p-0 shadow-none">
      <CardTitle title="Industries with the most leaders" note={industries.length > MOST_INDUSTRIES ? `The first ${MOST_INDUSTRIES} of ${industries.length}` : null} />
      <div className={industries.length > 10 ? "flex h-[20rem] flex-col" : ""}>
        <DataTable
          rows={industries.slice(0, MOST_INDUSTRIES)}
          columns={fitPhone(columns)}
          viewId="market-leader-industries"
          getRowId={(row) => row.name}
          onRowClick={open}
          height={industries.length > 10 ? "fill" : "natural"}
          showColumnToggle={false}
          showDensityToggle={false}
          persistColumns={false}
          enableSorting={false}
          emptyLabel="None."
        />
      </div>
    </Card>
  );
}

function Stocks({ rows, week, asOf, state, joined }: { rows: RotationRow[]; week: number; asOf: string; state: LeaderState | null; joined: Set<string> | null }) {
  const leaders = useMemo(
    () =>
      rows
        .filter((row) => (state ? row.stock?.leaderState === state : row.stock?.leaderState != null))
        .sort((a, b) => (b.stock?.rating ?? -1) - (a.stock?.rating ?? -1) || a.label.localeCompare(b.label)),
    [rows, state],
  );
  const columns: GridColumn<RotationRow>[] = [
    {
      id: "stock",
      label: "Stock",
      always: true,
      accessor: (row) => row.label,
      cell: (row) => (
        <span>
          {row.ticker ? <TickerLink ticker={row.ticker} asOf={asOf} /> : row.name}{" "}
          <span className="text-ink-muted">
            <span className="hidden sm:inline">{row.ticker ? row.name : null}</span>
            {joined?.has(row.key) ? <span className="whitespace-nowrap"> · joined this week</span> : null}
          </span>
        </span>
      ),
    },
    { id: "industry", label: "Industry", accessor: (row) => row.industry, cell: (row) => row.industry ?? "Unknown", ...NARROW },
    {
      id: "zone",
      label: "Rotation zone",
      accessor: (row) => zoneAt(row, week),
      cell: (row) => <Signal tone={zoneSignal(zoneAt(row, week))}>{zoneAt(row, week) ?? undefined}</Signal>,
    },
    { id: "rating", label: "Strength rank", align: "right", accessor: (row) => row.stock?.rating, cell: (row) => formatNumber(row.stock?.rating, { digits: 0 }), ...NARROW },
    {
      id: "day",
      label: "Day",
      align: "right",
      accessor: (row) => row.stock?.dayReturn,
      cell: (row) => <Change value={row.stock?.dayReturn == null ? null : row.stock.dayReturn * 100} unit="%" />,
    },
    {
      id: "ranges",
      label: "Daily ranges from 21-day",
      align: "right",
      accessor: (row) => row.stock?.rangesFromEma21d,
      cell: (row) => formatNumber(row.stock?.rangesFromEma21d, { digits: 1, sign: "always" }),
    },
  ];
  return (
    <Card data-testid="leader-stocks" className="min-w-0 p-0 shadow-none">
      <CardTitle title={STATES.find((s) => s.id === state)?.label ?? "All leaders"} note={plural(leaders.length, "stock")} />
      <div className={leaders.length > 15 ? "flex h-[32rem] flex-col" : ""}>
        <DataTable
          rows={leaders}
          columns={fitPhone(columns)}
          viewId="market-leader-stocks"
          getRowId={(row) => row.key}
          height={leaders.length > 15 ? "fill" : "natural"}
          showColumnToggle={false}
          showDensityToggle={false}
          persistColumns={false}
          enableSorting={false}
          emptyLabel="None."
        />
      </div>
    </Card>
  );
}

export function LeadersTab({ asOf, onRotation }: { asOf: string; onRotation: (view: Partial<RotationView>) => void }) {
  const [state, setState] = useState<LeaderState | null>(null);
  const days = useLeaderDays(asOf);
  const stocks = useRotation(asOf, "stock");
  const sessions = stocks.data?.sessions ?? [];
  const read = sessions[sessions.length - 1] ?? null;
  const now = useLeaderStocks(read);
  const before = useLeaderStocks(sessions[sessions.length - 2] ?? null);
  const changes = useMemo(() => (now.data && before.data ? leaderChanges(now.data, before.data) : null), [now.data, before.data]);

  return (
    <>
      <Loaded query={days} what="the leaders" empty={(rows) => (rows.length ? null : `No leader figures are stored on or before ${formatDate(asOf)}.`)}>
        {(rows) => {
          const today = rows[rows.length - 1];
          const earlier = ago(rows, TWO_WEEKS);
          return (
            <>
              <SessionNote asOf={asOf} read={today.date} testId="leaders-session-note" />
              <Lead title={leadersLead(today, earlier)}>
                <Reading first tone={shareSignal(today.held)} threshold={THRESHOLDS.share} />
                <p className="text-[12px] text-ink-muted">
                  A leader is a stock in the top tenth for relative strength that trades at least $100 million a day.{" "}
                  {today.leaders === null ? "How many there are now is unknown." : `There are ${formatNumber(today.leaders)} now${changes ? `: ${changes.joined.size} joined this week and ${changes.left} left` : ""}.`}
                </p>
              </Lead>
              <States now={today} before={earlier} state={state} onState={setState} />
              <Card data-testid="leader-health" className="min-w-0 p-0 shadow-none">
                <CardTitle title="Are the leaders holding up?" note="Percent of the leaders of 20 sessions earlier that closed above their 50-day average." />
                <SeriesChart
                  name="Leaders still above the 50-day average"
                  data={rows.slice(-CHART_SESSIONS)}
                  series={[{ key: "held", name: "Still above the 50-day average", color: LINE.main }]}
                  format={(value) => formatPercent(value, { digits: 0 })}
                  level={0.5}
                />
              </Card>
            </>
          );
        }}
      </Loaded>
      <Loaded query={stocks} what="the leading stocks" empty={(answer) => (answer.rows.length && answer.sessions.length ? null : `No stock figures are stored on or before ${formatDate(asOf)}.`)}>
        {(answer) => (
          <>
            {/* The list's own session, when it isn't the one named above. */}
            {days.data && read !== days.data[days.data.length - 1]?.date ? <SessionNote asOf={asOf} read={read} /> : null}
            <ByIndustry rows={answer.rows} onRotation={onRotation} />
            <Stocks rows={answer.rows} week={answer.sessions.length - 1} asOf={asOf} state={state} joined={changes?.joined ?? null} />
          </>
        )}
      </Loaded>
    </>
  );
}
