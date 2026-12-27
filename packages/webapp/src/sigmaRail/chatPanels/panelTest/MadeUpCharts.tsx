/** The panel test's charts: made-up lines drawn with the chart library Studio uses. */
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "@sb/webapp-core/components/ui/chart";

import { axisSpanDays, formatAxisDate } from "../../lib/format";
import { madeUpLines, type MadeUpPoint } from "./madeUpLines";
import { WORDS } from "./words";

/** The strategy's blue reads on a light and on a dark page; the benchmark takes the page's own text colour. */
const LINES = [
  { key: "strategy", name: WORDS.charts.strategy, stroke: "#3b82f6", dash: undefined },
  { key: "benchmark", name: WORDS.charts.benchmark, stroke: "currentColor", dash: "5 3" },
] as const;

const TICK = { fill: "currentColor", fontSize: 12 };
const AXIS = { stroke: "currentColor", strokeOpacity: 0.4 };

function PointValues({ active, payload }: { active?: boolean; payload?: readonly { payload?: MadeUpPoint }[] }) {
  const point = payload?.[0]?.payload;
  if (!active || !point) return null;
  return (
    <div className="point">
      <div>{point.date}</div>
      {LINES.map(({ key, name }) => (
        <div key={key}>{`${name}: ${point[key].toFixed(2)}`}</div>
      ))}
    </div>
  );
}

function MadeUpChart({ sessions }: { sessions: number }) {
  const points = madeUpLines(sessions);
  const span = axisSpanDays(points[0].date, points[points.length - 1].date);
  // Four dates, set in from the edges so that none is cut at 320 points wide.
  const ticks = [1, 3, 5, 7].map((eighth) => points[Math.floor((points.length * eighth) / 8)].date);
  return (
    <figure>
      <h3>{WORDS.charts.sessions(sessions)}</h3>
      <figcaption>
        {LINES.map(({ key, name, stroke, dash }) => (
          <span key={key}>
            <svg width="22" height="8" aria-hidden="true">
              <line x1="0" y1="4" x2="22" y2="4" stroke={stroke} strokeWidth="2" strokeDasharray={dash} />
            </svg>
            {name}
          </span>
        ))}
      </figcaption>
      <ResponsiveContainer width="100%" height={180}>
        <LineChart data={points} margin={{ top: 8, right: 4, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="currentColor" strokeOpacity={0.15} vertical={false} />
          <XAxis dataKey="date" ticks={ticks} interval={0} tick={TICK} axisLine={AXIS} tickLine={AXIS} tickFormatter={(date) => formatAxisDate(date, span)} />
          <YAxis domain={["auto", "auto"]} width={36} tick={TICK} axisLine={false} tickLine={false} />
          <Tooltip content={<PointValues />} isAnimationActive={false} />
          {LINES.map(({ key, name, stroke, dash }) => (
            <Line key={key} dataKey={key} name={name} type="linear" stroke={stroke} strokeWidth={1.5} strokeDasharray={dash} dot={false} isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </figure>
  );
}

export function MadeUpCharts() {
  return (
    <>
      <h2>{WORDS.charts.title}</h2>
      <p>{WORDS.charts.madeUp}</p>
      <p>{WORDS.charts.hint}</p>
      <MadeUpChart sessions={250} />
      <MadeUpChart sessions={1000} />
    </>
  );
}
