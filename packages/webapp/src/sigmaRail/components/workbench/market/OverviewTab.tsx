import { useMemo, useState, type ReactNode } from "react";
import { Card } from "@sb/webapp-core/components/ui/card";
import { INDEX_FUNDS, WHOLE_MARKET, type GroupDay, type IndexDay, type LeaderDay, type Rotation } from "../../../api/marketData";
import { formatDate, formatMoney, formatNumber } from "../../../lib/format";
import { joinWords } from "../../../lib/joinWords";
import { zoneMoves, type ZoneMove } from "../../../market/rotation";
import { indexSignal, shareSignal, THRESHOLDS } from "../../../market/signals";
import { useGroupSeries, useGroupsOn, useIndexDays, useLeaderDays, useLeaderStocks, useRotation } from "../../../market/useMarketData";
import { ago, comparedSessions, fromAverage, highsLessLows, inZone, leaderChanges, leadersUnknownOn, MONTH, overviewLead, sectorChangeWords, share, signed, WEEK, zonesKnown } from "../../../market/words";
import type { MarketSection } from "../../../routes";
import { DataTable, type GridColumn } from "../../DataTable";
import type { QueryState } from "../../PanelState";
import { Signal } from "../../Signal";
import { Measures } from "./Measures";
import { CardTitle, Change, Lead, Loaded, NameButton, Reading, Statement, fitPhone } from "./parts";
import type { RotationView } from "./RotationTab";
import { LINE, SeriesChart } from "./SeriesChart";

const CHART_SESSIONS = 90;

type Fund = { ticker: string; name: string; now: IndexDay | undefined };

/** Each fund on the page's session; one with no row that day is unknown, not its older row. */
function fundsOn(days: IndexDay[], date: string): Fund[] {
  return INDEX_FUNDS.map((fund) => ({ ...fund, now: days.find((day) => day.ticker === fund.ticker && day.date === date) }));
}

function Step({ title, figure, children, onOpen, reading }: { title: string; figure: string; children: ReactNode; onOpen?: () => void; reading?: ReactNode }) {
  const body = (
    <>
      <span className="block text-[12px] font-semibold text-heading">{title}</span>
      <span className="block text-xl font-semibold tabular-nums text-ink">{figure}</span>
      <span className="block text-[12px] text-ink-muted">{children}</span>
    </>
  );
  return (
    <Card className="min-w-0 space-y-1.5 px-3 py-2 shadow-none">
      {onOpen ? (
        <button type="button" onClick={onOpen} className="block w-full rounded-sm text-left hover:underline focus-visible:outline focus-visible:outline-2">
          {body}
        </button>
      ) : (
        <div>{body}</div>
      )}
      {reading}
    </Card>
  );
}

const distanceColumn = (id: "ema21d" | "sma50d" | "sma200d", label: string): GridColumn<Fund> => ({
  id,
  label,
  align: "right",
  accessor: (fund) => fromAverage(fund.now, id),
  cell: (fund) => {
    const distance = fromAverage(fund.now, id);
    return <Change value={distance === null ? null : distance * 100} unit="%" />;
  },
});

function Indexes({ days, session }: { days: IndexDay[]; session: string }) {
  const [ticker, setTicker] = useState<string>(INDEX_FUNDS[0].ticker);
  const funds = useMemo(() => fundsOn(days, session), [days, session]);
  const own = useMemo(() => days.filter((day) => day.ticker === ticker), [days, ticker]);
  const fund = funds.find((f) => f.ticker === ticker)!;
  const from21 = fromAverage(fund.now, "ema21d");
  const average = fund.now?.ema21d;
  const averageBefore = fund.now ? ago(own, WEEK)?.ema21d : null;
  const columns: GridColumn<Fund>[] = [
    {
      id: "name",
      label: "Index",
      always: true,
      accessor: (f) => f.name,
      cell: (f) => (
        <NameButton pressed={f.ticker === ticker} onClick={() => setTicker(f.ticker)}>
          {f.name}
          <span className="ml-1.5 hidden font-normal text-ink-muted sm:inline">{f.ticker}</span>
        </NameButton>
      ),
    },
    distanceColumn("ema21d", "21-day"),
    distanceColumn("sma50d", "50-day"),
    distanceColumn("sma200d", "200-day"),
    {
      id: "reading",
      label: "Reading",
      accessor: (f) => indexSignal(f.now?.close, f.now?.ema21d, f.now?.sma50d),
      cell: (f) => <Signal tone={indexSignal(f.now?.close, f.now?.ema21d, f.now?.sma50d)} />,
    },
  ];
  return (
    <div className="grid items-start gap-2 [@container_market_(min-width:800px)]:grid-cols-2">
      <Card data-testid="market-index-chart" className="min-w-0 p-0 shadow-none">
        <CardTitle title={fund.name} note={`Shown by ${fund.ticker}, the last ${Math.min(CHART_SESSIONS, own.length)} sessions`} />
        <Statement
          title={
            from21 === null
              ? `Where ${fund.name} stands against its 21-day average is unknown`
              : `${fund.name} is ${formatNumber(Math.abs(from21) * 100, { digits: 1 })}% ${from21 >= 0 ? "above" : "below"} its 21-day average`
          }
        >
          {average != null && averageBefore != null ? `That average is ${average > averageBefore ? "higher than" : average < averageBefore ? "lower than" : "the same as"} a week ago.` : null}
        </Statement>
        <SeriesChart
          name={fund.name}
          data={own.slice(-CHART_SESSIONS)}
          series={[
            { key: "close", name: "Close", color: LINE.main },
            { key: "ema21d", name: "21-day average", color: LINE.third, dash: "2 3" },
            { key: "sma50d", name: "50-day average", color: LINE.second, dash: "7 4" },
          ]}
          format={(value) => formatMoney(value, { digits: 2 })}
          tick={(value) => formatNumber(value, { digits: 0 })}
        />
      </Card>
      <Card data-testid="market-indexes" className="min-w-0 p-0 shadow-none">
        <CardTitle title="Distance from average" />
        <DataTable
          rows={funds}
          columns={fitPhone(columns)}
          viewId="market-indexes"
          getRowId={(f) => f.ticker}
          onRowClick={(f) => setTicker(f.ticker)}
          rowHighlight={(f) => f.ticker === ticker}
          height="natural"
          showColumnToggle={false}
          showDensityToggle={false}
          persistColumns={false}
          enableSorting={false}
          emptyLabel="None."
        />
        <p className="px-3 py-1.5 text-[11px] text-ink-muted">{THRESHOLDS.index}</p>
      </Card>
    </div>
  );
}

function ChangeRow({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="px-3 py-2 text-[12px]">
      <h4 className="font-semibold text-heading">{title}</h4>
      <div>{children}</div>
    </div>
  );
}

const isFor = (answer: Rotation, session: string) => ago(answer.sessions, 0) === session;
const noRotation = (session: string) => `No rotation figures are stored for ${formatDate(session)}.`;

/** What moved over the last week, each name opening Rotation on it. */
function WeekChanges({ session, market, leaders, onRotation, onSection }: { session: string; market: GroupDay[]; leaders: QueryState<LeaderDay[]>; onRotation: (view: Partial<RotationView>) => void; onSection: (section: MarketSection) => void }) {
  const sectors = useRotation(session, "sector");
  const industries = useRotation(session, "industry");
  const before = sectors.data && isFor(sectors.data, session) ? (ago(sectors.data.sessions, 1) ?? null) : null;
  const leadersNow = useLeaderStocks(before ? session : null);
  const leadersBefore = useLeaderStocks(before);
  /** Why a rotation answer can't be compared with the week before, or null. */
  const notCompared = (answer: Rotation) =>
    !isFor(answer, session) ? noRotation(session) : answer.sessions.length < 2 ? "No session a week earlier is stored to compare with." : null;
  const names = ({ rows, sessions }: Rotation, level: "sector" | "industry", which: (move: ZoneMove) => boolean, words?: (move: ZoneMove) => string) => {
    const last = sessions.length - 1;
    const unknown = rows.length - zonesKnown(rows, last - 1, last);
    if (unknown === rows.length) return "Unknown.";
    const list = zoneMoves(rows, last).filter(which);
    return (
      <>
        {list.length === 0 ? (
          "None. "
        ) : (
          <ul className="flex flex-wrap gap-x-3">
            {list.map((move) => (
              <li key={move.item.key}>
                <NameButton onClick={() => onRotation({ level, picked: move.item.key })}>{move.item.name}</NameButton>
                {words ? `: ${words(move)}` : null}
              </li>
            ))}
          </ul>
        )}
        {unknown ? <span className="text-ink-muted">Unknown for {`${formatNumber(unknown)} of ${formatNumber(rows.length)}`}.</span> : null}
      </>
    );
  };
  const highs = (day: GroupDay | undefined) => {
    const net = highsLessLows(day);
    return net === null ? "unknown" : signed(net, 0);
  };
  const weekAgo = ago(market, WEEK);
  return (
    <Card data-testid="market-week" className="min-w-0 p-0 shadow-none">
      <CardTitle title="What changed this week" note={before ? `${formatDate(before)} to ${formatDate(session)}` : null} />
      <div className="divide-y">
        <ChangeRow title="Sectors that changed zone">
          <Loaded query={sectors} what="the sectors' rotation" empty={notCompared}>
            {(answer) => names(answer, "sector", () => true, (move) => `${move.from} to ${move.to}`)}
          </Loaded>
        </ChangeRow>
        <ChangeRow title="Industries that started leading">
          <Loaded query={industries} what="the industries' rotation" empty={notCompared}>
            {(answer) => names(answer, "industry", (move) => move.to === "Leading")}
          </Loaded>
        </ChangeRow>
        <ChangeRow title="Industries that stopped leading">
          <Loaded query={industries} what="the industries' rotation" empty={notCompared}>
            {(answer) => names(answer, "industry", (move) => move.from === "Leading")}
          </Loaded>
        </ChangeRow>
        <ChangeRow title="Leading stocks">
          {/* The week before comes from the sectors' answer, so its failure is said here too. */}
          <Loaded query={sectors} what="the week to compare" empty={notCompared}>
            {() => (
              <Loaded
                query={leaders}
                what="the leaders"
                empty={(rows) => {
                  const unknownOn = leadersUnknownOn(rows, [session, before!]);
                  return unknownOn ? `Unknown: the leaders of ${formatDate(unknownOn)} aren't known.` : null;
                }}
              >
                {() => (
                  <Loaded query={leadersNow} what="the leading stocks">
                    {(now) => (
                      <Loaded query={leadersBefore} what="the leading stocks a week earlier">
                        {(earlier) => {
                          const changes = leaderChanges(now, earlier);
                          return (
                            <>
                              {changes.joined.size} joined the list and {changes.left} left it. <NameButton onClick={() => onSection("leaders")}>See the leaders</NameButton>
                            </>
                          );
                        }}
                      </Loaded>
                    )}
                  </Loaded>
                )}
              </Loaded>
            )}
          </Loaded>
        </ChangeRow>
        <ChangeRow title="New highs and lows">
          New 52-week highs minus lows: {highs(ago(market, 0))} on {formatDate(session)}
          {weekAgo ? `, ${highs(weekAgo)} on ${formatDate(weekAgo.date)}` : ""}.
        </ChangeRow>
      </div>
    </Card>
  );
}

export function OverviewTab({ asOf, onSection, onRotation }: { asOf: string; onSection: (section: MarketSection) => void; onRotation: (view: Partial<RotationView>) => void }) {
  const market = useGroupSeries(asOf, "market", WHOLE_MARKET);
  // Every figure on the tab is for one session: the latest the market's tables hold by the chosen date.
  // Without one, each part reads the chosen date itself and says when it has nothing for it.
  const stored = ago(market.data ?? [], 0)?.date;
  const session = stored ?? (market.isPending ? "" : asOf);
  const indexes = useIndexDays(session);
  const compared = useMemo(() => comparedSessions(market.data ?? []), [market.data]);
  const groups = useGroupsOn(compared);
  const sectors = useRotation(session, "sector");
  const leaders = useLeaderDays(session);

  const funds = useMemo(() => fundsOn(indexes.data ?? [], session), [indexes.data, session]);
  const spy = funds[0].now;
  const known = funds.filter((fund) => fromAverage(fund.now, "ema21d") !== null);
  const waiting = (query: { data?: unknown; error?: unknown }) => query.data === undefined && !query.error;
  const figure = (query: { data?: unknown; error?: unknown }, text: string) => (waiting(query) ? "…" : text);

  const days = market.data ?? [];
  const now = ago(days, 0);
  const above = now?.above.sma50d;
  const held = leaders.data?.find((day) => day.date === session)?.held;
  const rotation = sectors.data && isFor(sectors.data, session) ? sectors.data : null;
  const last = (rotation?.sessions.length ?? 0) - 1;
  const zoned = rotation ? zonesKnown(rotation.rows, last) : 0;
  const leading = rotation && zoned ? inZone(rotation.rows, "Leading", last) : null;
  const sectorsChanged = (rows: GroupDay[]) => {
    const on = (date: string | undefined) => new Map(rows.filter((g) => g.level === "sector" && g.date === date).map((g) => [g.name, g.above.sma50d]));
    const before = on(ago(days, MONTH)?.date);
    return [...on(now?.date)].map(([name, value]) => ({ name, now: value, before: before.get(name) ?? null }));
  };

  return (
    <>
      <Loaded query={market} what="the market's breadth" empty={(rows) => (rows.length ? null : `No breadth figures are stored on or before ${formatDate(asOf)}.`)}>
        {(rows) => (
          <>
            {stored && stored !== asOf ? (
              <p data-testid="overview-session-note" className="text-xs text-ink-muted">
                No market figures are stored for {formatDate(asOf)}. Every figure here is for {formatDate(stored)}, the latest session that has them.
              </p>
            ) : null}
            {waiting(indexes) ? null : (
              <Lead title={overviewLead(spy, above, ago(rows, MONTH)?.above.sma50d)}>
                {groups.data ? <p className="text-[12px] text-ink-muted">{sectorChangeWords(sectorsChanged(groups.data))}</p> : null}
              </Lead>
            )}
          </>
        )}
      </Loaded>
      <div data-testid="market-steps" className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <Step
          title="1. Price"
          figure={figure(indexes, known.length ? `${known.filter((fund) => fromAverage(fund.now, "ema21d")! > 0).length} of ${known.length} above` : "Unknown")}
          reading={<Reading first of="S&P 500" tone={indexSignal(spy?.close, spy?.ema21d, spy?.sma50d)} threshold={THRESHOLDS.index} />}
        >
          index funds above their 21-day average
          {indexes.data && known.length < funds.length ? `; not stored for ${joinWords(funds.filter((fund) => !known.includes(fund)).map((fund) => fund.ticker))}` : ""}
        </Step>
        <Step title="2. Breadth" figure={figure(market, above == null ? "Unknown" : share(above))} onOpen={() => onSection("breadth")} reading={<Reading tone={shareSignal(above)} threshold={THRESHOLDS.share} />}>
          of stocks above their 50-day average; {share(ago(days, WEEK)?.above.sma50d)} a week ago
        </Step>
        <Step title="3. Rotation" figure={figure(sectors, leading ? `${leading.length} leading` : "Unknown")} onOpen={() => onSection("rotation")}>
          {rotation && leading
            ? `of ${zoned} sectors${leading.length ? `: ${joinWords(leading)}` : ""}${zoned < rotation.rows.length ? `; unknown for ${rotation.rows.length - zoned}` : ""}`
            : waiting(sectors)
              ? "of the sectors"
              : "No sector's zone is known."}
        </Step>
        <Step title="4. Leaders" figure={figure(leaders, held == null ? "Unknown" : share(held))} onOpen={() => onSection("leaders")} reading={<Reading tone={shareSignal(held)} threshold={THRESHOLDS.share} />}>
          of the leaders of 20 sessions ago are above their 50-day average
        </Step>
      </div>
      <Loaded query={indexes} what="the index funds' prices" empty={(rows) => (rows.some((row) => row.date === session) ? null : `No index fund prices are stored for ${formatDate(session)}.`)}>
        {(rows) => <Indexes days={rows} session={session} />}
      </Loaded>
      <WeekChanges session={session} market={days} leaders={leaders} onRotation={onRotation} onSection={onSection} />
      <Measures asOf={session} exact={stored !== undefined} />
    </>
  );
}
