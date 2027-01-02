import { useMemo, useState } from "react";
import { Card } from "@sb/webapp-core/components/ui/card";
import { WHOLE_MARKET, type Average, type GroupDay, type GroupLevel, type McclellanDay, type McclellanUniverse } from "../../../api/marketData";
import { axisSpanDays, formatAxisDate, formatDate, formatNumber, formatPercent, MISSING } from "../../../lib/format";
import { MCCLELLAN_ABOUT, mcclellanSignal, shareSignal, THRESHOLDS } from "../../../market/signals";
import { useGroupSeries, useGroupsOn, useMcclellan } from "../../../market/useMarketData";
import { ago, AVERAGE_WORDS, breadthLead, comparedSessions, HEAT_STEPS, MONTH, pointsChange, share } from "../../../market/words";
import { About } from "../../About";
import { CardTitle, Change, Lead, Loaded, NameButton, Reading, SessionNote, Statement, Toggle } from "./parts";
import { LINE, SeriesChart } from "./SeriesChart";

const AVERAGES = [["ema21d", "21-day"], ["sma50d", "50-day"], ["sma200d", "200-day"]] as const;
const UNIVERSES = [["sp500", "S&P 500"], ["broad_market", "Broad market"]] as const;
/** The company sizes, largest first, as they are stored. */
const SIZES = ["Over $200 billion", "$10 to $200 billion", "$2 to $10 billion", "Under $2 billion"];
const CHART_SESSIONS = 90;
/** Steps further back than this are left out where the page is narrow. */
const NARROW_STEPS = 20;

type Group = { level: GroupLevel; name: string };
type HeatRow = Group & { title: string; members: number | null; values: Array<number | null>; change: number | null };

/** A cell's color strength: none at 10% of stocks or under, full at 85% or over. */
const heat = (value: number) => Math.min(1, Math.max(0, (value * 100 - 10) / 75)) * 0.4;

function heatRow(group: Group, title: string, days: GroupDay[], dates: Array<string | undefined>, monthDate: string | undefined, average: Average): HeatRow {
  const byDate = new Map(days.map((day) => [day.date, day]));
  const at = (date: string | undefined) => (date ? (byDate.get(date)?.above[average] ?? null) : null);
  const values = dates.map(at);
  const now = values[values.length - 1];
  const before = at(monthDate);
  return {
    ...group,
    title,
    members: byDate.get(dates[dates.length - 1] ?? "")?.members ?? null,
    values,
    change: pointsChange(now, before),
  };
}

function HeatTable({ market, groups, average, picked, onPick }: { market: GroupDay[]; groups: GroupDay[]; average: Average; picked: Group | null; onPick: (group: Group | null) => void }) {
  const steps = HEAT_STEPS.filter((back) => ago(market, back) !== undefined);
  const dates = steps.map((back) => ago(market, back)?.date);
  const monthDate = ago(market, MONTH)?.date;
  const span = axisSpanDays(dates[0], dates[dates.length - 1]);
  const rowsOf = (level: "sector" | "size") =>
    [...new Set(groups.filter((day) => day.level === level).map((day) => day.name))].map((name) =>
      heatRow({ level, name }, name, groups.filter((day) => day.level === level && day.name === name), dates, monthDate, average),
    );
  const now = (row: HeatRow) => row.values[row.values.length - 1] ?? -1;
  const sizeAt = (row: HeatRow) => (SIZES.includes(row.name) ? SIZES.indexOf(row.name) : SIZES.length);
  const all = heatRow({ level: "market", name: WHOLE_MARKET }, "Broad market", market, dates, monthDate, average);
  const sectors = rowsOf("sector").sort((a, b) => now(b) - now(a) || a.name.localeCompare(b.name));
  const sizes = rowsOf("size").sort((a, b) => sizeAt(a) - sizeAt(b));
  const narrow = (back: number) => (back > NARROW_STEPS ? "hidden [@container_market_(min-width:640px)]:table-cell" : "");

  const row = (r: HeatRow) => {
    const chosen = r.level === "market" ? picked === null : picked?.level === r.level && picked.name === r.name;
    const pick = () => onPick(r.level === "market" || chosen ? null : { level: r.level, name: r.name });
    return (
      <tr key={`${r.level}-${r.name}`} onClick={pick} className={`cursor-pointer border-b hover:bg-surface-sunk ${chosen ? "bg-surface-sunk" : ""}`}>
        <th scope="row" className="px-2 py-1 text-left font-normal">
          <NameButton pressed={chosen} onClick={pick}>
            {r.title}
          </NameButton>{" "}
          <span className="text-[11px] text-ink-muted">{formatNumber(r.members)}</span>
        </th>
        {r.values.map((value, i) => (
          <td
            key={steps[i]}
            className={`px-1 py-1 text-right tabular-nums sm:px-2 ${narrow(steps[i])}`}
            style={value === null ? undefined : { backgroundColor: `hsl(var(--info-text) / ${heat(value).toFixed(2)})` }}
          >
            {value === null ? MISSING : formatPercent(value, { digits: 0 })}
          </td>
        ))}
        <td className="px-1 py-1 text-right sm:px-2">
          <Change value={r.change} digits={0} />
        </td>
      </tr>
    );
  };

  return (
    <table data-testid="breadth-table" className="w-full border-collapse text-[12px]">
      <caption className="px-3 py-1.5 text-left text-[11px] text-ink-muted">
        Percent of stocks above their {AVERAGE_WORDS[average]} average. The stronger a cell&apos;s color, the more stocks are above it. Month change is against the column {MONTH} sessions earlier, in points.
      </caption>
      <thead>
        <tr className="border-b text-[11px] text-ink-muted">
          <th scope="col" className="px-2 py-1 text-left font-medium">
            Group
          </th>
          {steps.map((back, i) => (
            <th key={back} scope="col" title={formatDate(dates[i])} className={`px-1 py-1 text-right font-medium sm:px-2 ${narrow(back)}`}>
              {formatAxisDate(dates[i]!, span)}
            </th>
          ))}
          <th scope="col" className="px-1 py-1 text-right font-medium sm:px-2">
            Month change
          </th>
        </tr>
      </thead>
      <tbody>
        {row(all)}
        {sectors.map(row)}
      </tbody>
      {sizes.length ? (
        <tbody>
          <tr className="border-b">
            <th scope="rowgroup" colSpan={steps.length + 2} className="px-2 pb-1 pt-3 text-left text-[12px] font-semibold text-heading">
              By company size
            </th>
          </tr>
          {sizes.map(row)}
        </tbody>
      ) : null}
    </table>
  );
}

function Compare({ asOf, market, group, average }: { asOf: string; market: GroupDay[]; group: Group | null; average: Average }) {
  const own = useGroupSeries(asOf, group?.level ?? "market", group?.name ?? WHOLE_MARKET);
  const words = `percent above the ${AVERAGE_WORDS[average]} average`;
  return (
    <Card data-testid="breadth-compare" className="min-w-0 p-0 shadow-none">
      <CardTitle title={`${group?.name ?? "Broad market"}: ${words}`} />
      <p className="px-3 pt-2 text-[12px] text-ink-muted">The line across the middle marks half of the stocks.</p>
      <Loaded query={own} what="this group's breadth" empty={(rows) => (rows.length ? null : "No breadth figures are stored for this group.")}>
        {(rows) => {
          const ofGroup = new Map(rows.map((day) => [day.date, day.above[average]]));
          const data = market.slice(-CHART_SESSIONS).map((day) => ({ date: day.date, group: ofGroup.get(day.date) ?? null, all: day.above[average] }));
          const all = { key: "all" as const, name: "Broad market", color: group ? LINE.second : LINE.main, dash: group ? "5 4" : undefined };
          return (
            <SeriesChart
              name={`${group?.name ?? "Broad market"}, ${words}`}
              data={data}
              series={group ? [{ key: "group" as const, name: group.name, color: LINE.main }, all] : [all]}
              format={share}
              tick={(value) => formatPercent(value, { digits: 0 })}
              level={0.5}
            />
          );
        }}
      </Loaded>
    </Card>
  );
}

const against = (value: number, level: number) => (value > level ? "above" : value < level ? "below" : "at");

function Mcclellan({ days }: { days: McclellanDay[] }) {
  const now = days[days.length - 1];
  const data = days.slice(-CHART_SESSIONS);
  // Both are stored as ratios: the oscillator is a few hundredths, the summation index their running sum.
  const to = (digits: number) => (value: number) => formatNumber(value, { digits });
  return (
    <>
      <div className="px-3 pt-2">
        <Reading tone={mcclellanSignal(now.mco, now.mcsi, now.mcsi_sma10)} threshold={THRESHOLDS.mcclellan} />
      </div>
      <div className="grid [@container_market_(min-width:800px)]:grid-cols-2">
        <div className="min-w-0">
          <Statement
            title={now.mcsi === null || now.mcsi_sma10 === null ? "Where the summation index stands against its 10-day average is unknown" : `The summation index is ${against(now.mcsi, now.mcsi_sma10)} its 10-day average`}
          >
            It is the running total of the oscillator. It rises on days the oscillator is above zero and falls on days it is below.
          </Statement>
          <SeriesChart
            name="McClellan summation index"
            data={data}
            series={[{ key: "mcsi", name: "Summation index", color: LINE.main }, { key: "mcsi_sma10", name: "10-day average", color: LINE.second, dash: "5 4" }]}
            format={to(2)}
            tick={to(1)}
          />
        </div>
        <div className="min-w-0">
          <Statement title={now.mco === null ? "The oscillator is unknown" : `The oscillator is ${against(now.mco, 0)} zero`}>It moves faster than the summation index, which turns when the oscillator crosses zero.</Statement>
          <SeriesChart name="McClellan oscillator" data={data} series={[{ key: "mco", name: "Oscillator", color: LINE.main }]} format={to(3)} tick={to(2)} level={0} />
        </div>
      </div>
    </>
  );
}

export function BreadthTab({ asOf }: { asOf: string }) {
  const [average, setAverage] = useState<Average>("sma50d");
  const [group, setGroup] = useState<Group | null>(null);
  const [universe, setUniverse] = useState<McclellanUniverse>("sp500");
  const market = useGroupSeries(asOf, "market", WHOLE_MARKET);
  const compared = useMemo(() => comparedSessions(market.data ?? []), [market.data]);
  const groups = useGroupsOn(compared);
  const mcclellan = useMcclellan(asOf, universe);

  const days = market.data ?? [];
  const nowDate = ago(days, 0)?.date;
  const monthDate = ago(days, MONTH)?.date;
  const shareOn = (date: string | undefined) => {
    const from = group ? (groups.data ?? []).filter((day) => day.level === group.level && day.name === group.name) : days;
    return from.find((day) => day.date === date)?.above[average];
  };
  const mcclellanDate = mcclellan.data?.[mcclellan.data.length - 1]?.date;

  return (
    <>
      <Loaded query={market} what="the market's breadth" empty={(rows) => (rows.length ? null : `No breadth figures are stored on or before ${formatDate(asOf)}.`)}>
        {(rows) => (
          <>
            <SessionNote asOf={asOf} read={nowDate} testId="breadth-session-note" />
            <Lead title={breadthLead(group?.name ?? null, average, shareOn(nowDate), shareOn(monthDate))}>
              <Reading first tone={shareSignal(shareOn(nowDate))} threshold={THRESHOLDS.share} />
              <p className="text-[12px] text-ink-muted">Pick a sector or size to compare it with the broad market.</p>
            </Lead>
            <Card className="min-w-0 p-0 shadow-none">
              <CardTitle title="Breadth by sector, one column a week">
                <div className="sm:ml-auto">
                  <Toggle label="Average" value={average} options={AVERAGES} onChange={setAverage} />
                </div>
              </CardTitle>
              <Loaded query={groups} what="the sectors' breadth">
                {(list) => <HeatTable market={rows} groups={list} average={average} picked={group} onPick={setGroup} />}
              </Loaded>
            </Card>
            <Compare asOf={asOf} market={rows} group={group} average={average} />
          </>
        )}
      </Loaded>
      <Card data-testid="breadth-mcclellan" className="min-w-0 p-0 shadow-none">
        <CardTitle title="McClellan oscillator and summation index">
          <About what="the McClellan figures">{MCCLELLAN_ABOUT}</About>
          <div className="sm:ml-auto">
            <Toggle label="Stocks counted" value={universe} options={UNIVERSES} onChange={setUniverse} />
          </div>
        </CardTitle>
        <Loaded query={mcclellan} what="the McClellan figures" empty={(rows) => (rows.length ? null : `No McClellan figures are stored on or before ${formatDate(asOf)}.`)}>
          {(rows) => (
            <>
              {/* Said here only when this table's last session differs from the one named above. */}
              {mcclellanDate !== nowDate ? (
                <div className="px-3 pt-2">
                  <SessionNote asOf={asOf} read={mcclellanDate} />
                </div>
              ) : null}
              <Mcclellan days={rows} />
            </>
          )}
        </Loaded>
      </Card>
    </>
  );
}
