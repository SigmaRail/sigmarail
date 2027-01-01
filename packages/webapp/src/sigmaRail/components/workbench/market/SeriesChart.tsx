import { useMemo, useState } from "react";
import { CartesianGrid, ChartTooltip, Line, LineChart, ResponsiveContainer, XAxis, YAxis, axisDefaults, gridDefaults } from "@sb/webapp-core/components/ui/chart";
import { axisSpanDays, formatAxisDate, formatDate, MISSING } from "../../../lib/format";
import { DataTable, type GridColumn } from "../../DataTable";
import { fitPhone } from "./parts";

/** The chart colors, from the theme: the line read first, the one it is read against, and a third. */
export const LINE = { main: "hsl(var(--info-text))", second: "hsl(var(--muted-foreground))", third: "hsl(var(--foreground))" };

export type Series<K extends string> = { key: K; name: string; color: string; dash?: string };
export type Point<K extends string> = { date: string } & Record<K, number | null>;

type Props<K extends string> = {
  /** Names the chart and its table. */
  name: string;
  data: Point<K>[];
  series: Series<K>[];
  format: (value: number) => string;
  tick?: (value: number) => string;
  /** A level the lines are read against, drawn across the chart. */
  level?: number;
};

/** Lines over sessions, with hover text, a key, and the same figures in a table that opens below. */
export function SeriesChart<K extends string>({ name, data, series, format, tick = format, level }: Props<K>) {
  const [open, setOpen] = useState(false);
  const span = axisSpanDays(data[0]?.date, data[data.length - 1]?.date);
  const newestFirst = useMemo(() => (open ? [...data].reverse() : []), [open, data]);
  const columns: GridColumn<Point<K>>[] = [
    { id: "date", label: "Session", accessor: (row) => row.date, always: true, cell: (row) => <span className="whitespace-nowrap">{formatDate(row.date)}</span> },
    ...series.map(
      (line): GridColumn<Point<K>> => ({
        id: line.key,
        label: line.name,
        align: "right",
        accessor: (row) => row[line.key],
        cell: (row) => {
          const value: number | null = row[line.key];
          return value === null ? MISSING : format(value);
        },
      }),
    ),
  ];
  return (
    <div>
      <div className="h-56 min-w-0 p-2" role="img" aria-label={`${name}. The same figures are in the table below it.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
            <CartesianGrid vertical={false} {...gridDefaults} />
            {level === undefined ? null : <CartesianGrid vertical={false} horizontalValues={[level]} stroke={LINE.second} strokeOpacity={0.7} />}
            <XAxis dataKey="date" tickFormatter={(value: string) => formatAxisDate(value, span)} minTickGap={28} {...axisDefaults} />
            <YAxis domain={level === undefined ? ["auto", "auto"] : [(low: number) => Math.min(low, level), (high: number) => Math.max(high, level)]} width={52} tickFormatter={tick} {...axisDefaults} />
            <ChartTooltip title={name} labelFormatter={(value) => formatDate(String(value))} formatter={(value) => (typeof value === "number" ? format(value) : MISSING)} />
            {/* The line read first is drawn last, over the others. */}
            {[...series].reverse().map((line) => (
              <Line key={line.key} type="linear" dataKey={line.key} name={line.name} stroke={line.color} strokeWidth={2} strokeDasharray={line.dash} dot={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      {series.length > 1 ? (
        <ul className="flex flex-wrap gap-x-4 px-3 text-[11px] text-ink-muted">
          {series.map((line) => (
            <li key={line.key} className="flex items-center gap-1.5">
              <svg width="20" height="6" aria-hidden="true">
                <line x1="0" x2="20" y1="3" y2="3" stroke={line.color} strokeWidth="2" strokeDasharray={line.dash} />
              </svg>
              {line.name}
            </li>
          ))}
        </ul>
      ) : null}
      <details className="px-3 py-1.5 text-[12px]" onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary className="cursor-pointer text-ink-muted hover:text-ink">The same figures in a table</summary>
        {open ? (
          <div className="mt-1 flex h-64 flex-col">
            <DataTable
              rows={newestFirst}
              columns={fitPhone(columns)}
              viewId="market-series"
              getRowId={(row) => row.date}
              showColumnToggle={false}
              showDensityToggle={false}
              persistColumns={false}
              enableSorting={false}
              emptyLabel="No session is stored."
            />
          </div>
        ) : null}
      </details>
    </div>
  );
}
