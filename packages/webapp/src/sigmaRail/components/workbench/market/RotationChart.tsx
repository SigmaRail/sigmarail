import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { axisTicks, chartScale, layoutChart, nearestSpot, NARROW_CHART, PAD, ZONE_WORDS, zoneOf, type Layout, type Range, type RotationItem, type RotationLevel, type Size, type Spot, type Zone } from "../../../market/rotation";
import { signed } from "../../../market/words";

export type RotationChartHandle = {
  /** Draws the chart at a week, which may lie between two; nothing in React renders again. */
  draw: (week: number) => void;
};

type Props = {
  items: RotationItem[];
  level: RotationLevel;
  /** The week drawn until `draw` says another. */
  week: number;
  range: Range;
  trail: number;
  picked: string | null;
  onPick: (key: string | null) => void;
};

/** Each zone's corner and its theme color. */
const QUADRANTS: ReadonlyArray<{ zone: Zone; token: string; right: boolean; top: boolean }> = [
  { zone: "Leading", token: "--positive", right: true, top: true },
  { zone: "Weakening", token: "--caution", right: true, top: false },
  { zone: "Lagging", token: "--negative", right: false, top: false },
  { zone: "Improving", token: "--info-text", right: false, top: true },
];

/** Theme colors, read from the page at each drawing so a change of theme is followed. */
function themeColors(element: Element) {
  const style = getComputedStyle(element);
  return (token: string, alpha = 1) => `hsl(${style.getPropertyValue(token).trim()} / ${alpha})`;
}

function paint(canvas: HTMLCanvasElement, size: Size, range: Range, level: RotationLevel, layout: Layout, anyPicked: boolean) {
  const ratio = window.devicePixelRatio || 1;
  const width = Math.round(size.width * ratio);
  const height = Math.round(size.height * ratio);
  if (canvas.width !== width || canvas.height !== height) {
    canvas.width = width;
    canvas.height = height;
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const color = themeColors(canvas);
  const font = getComputedStyle(canvas).fontFamily || "sans-serif";
  const scale = chartScale(size, range);
  const right = size.width - PAD.right;
  const bottom = size.height - PAD.bottom;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, size.width, size.height);

  ctx.font = `600 14px ${font}`;
  for (const { zone, token, right: onRight, top } of QUADRANTS) {
    ctx.fillStyle = color(token, 0.08);
    ctx.fillRect(onRight ? scale.centerX : PAD.left, top ? PAD.top : scale.centerY, scale.centerX - PAD.left, scale.centerY - PAD.top);
    ctx.fillStyle = color(token);
    ctx.textAlign = onRight ? "right" : "left";
    ctx.fillText(zone, onRight ? right - 8 : PAD.left + 8, top ? PAD.top + 19 : bottom - 9);
  }

  const muted = color("--muted-foreground");
  ctx.strokeStyle = color("--muted-foreground", 0.6);
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(PAD.left, scale.centerY);
  ctx.lineTo(right, scale.centerY);
  ctx.moveTo(scale.centerX, PAD.top);
  ctx.lineTo(scale.centerX, bottom);
  ctx.stroke();

  ctx.font = `11px ${font}`;
  ctx.fillStyle = muted;
  ctx.textAlign = "center";
  for (const value of axisTicks(range.strength)) ctx.fillText(value === 0 ? "0" : `${signed(value, 0)}%`, scale.x(value), bottom + 14);
  ctx.fillText(
    size.width < NARROW_CHART ? "Behind the market ← → ahead of it" : "Behind the market ← strength against the average stock → ahead of it",
    scale.centerX,
    size.height - 3,
  );
  ctx.textAlign = "right";
  for (const value of axisTicks(range.change)) ctx.fillText(value === 0 ? "0" : signed(value, 0), PAD.left - 5, scale.y(value) + 4);

  const active = color("--info-text");
  for (const trail of layout.trails) {
    const shade = trail.active ? active : muted;
    ctx.lineWidth = trail.active ? 2.5 : 1.5;
    ctx.strokeStyle = shade;
    ctx.fillStyle = shade;
    for (let i = 1; i < trail.points.length; i += 1) {
      const from = trail.points[i - 1];
      const to = trail.points[i];
      // The path fades toward its oldest week.
      ctx.globalAlpha = (trail.active ? 0.95 : anyPicked ? 0.18 : 0.5) * (0.25 + (0.75 * i) / trail.points.length);
      ctx.beginPath();
      ctx.moveTo(from.x, from.y);
      ctx.lineTo(to.x, to.y);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(from.x, from.y, 2, 0, 2 * Math.PI);
      ctx.fill();
    }
  }

  const many = layout.spots.length > 40;
  const card = color("--card");
  const ink = color("--foreground");
  ctx.lineWidth = 1.5;
  for (const spot of layout.spots) {
    const radius = spot.active ? 7 : level === "sector" ? 6 : many ? 3.5 : 5;
    const shade = spot.active ? active : ink;
    ctx.globalAlpha = spot.active ? 1 : anyPicked ? 0.45 : many ? 0.7 : 0.85;
    ctx.fillStyle = spot.beyond ? card : shade;
    ctx.strokeStyle = spot.beyond ? shade : card;
    ctx.beginPath();
    ctx.arc(spot.x, spot.y, radius, 0, 2 * Math.PI);
    ctx.fill();
    ctx.stroke();
  }

  ctx.globalAlpha = 1;
  ctx.lineJoin = "round";
  ctx.lineWidth = 3;
  ctx.strokeStyle = card;
  ctx.fillStyle = ink;
  for (const label of layout.labels) {
    ctx.font = `${label.active ? 700 : 400} 12px ${font}`;
    ctx.textAlign = label.align;
    ctx.strokeText(label.text, label.x, label.y);
    ctx.fillText(label.text, label.x, label.y);
  }
}

/**
 * The rotation chart, drawn on a canvas so 1,500 stocks move smoothly: playing calls `draw` once a
 * frame and React renders nothing. The page's table and lists say and do the same for a keyboard.
 */
export const RotationChart = forwardRef<RotationChartHandle, Props>(function RotationChart({ items, level, week, range, trail, picked, onPick }, ref) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const layout = useRef<Layout>({ spots: [], trails: [], labels: [] });
  const at = useRef(week);
  const hovered = useRef<string | null>(null);
  const [width, setWidth] = useState(0);
  const [hover, setHover] = useState<Spot | null>(null);

  const height = width < NARROW_CHART ? width : Math.min(560, Math.round(width * 0.74));

  const draw = useCallback(() => {
    if (!canvas.current || width === 0) return;
    const size = { width, height };
    layout.current = layoutChart({ items, level, week: at.current, range, size, trail, picked, hovered: hovered.current });
    paint(canvas.current, size, range, level, layout.current, picked !== null);
  }, [items, level, range, trail, picked, width, height]);

  useImperativeHandle(
    ref,
    () => ({
      draw: (next) => {
        at.current = next;
        draw();
      },
    }),
    [draw],
  );

  useEffect(() => {
    at.current = week;
  }, [week]);
  useEffect(draw, [draw, week]);

  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const observer = new MutationObserver(draw);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "data-theme-preset"] });
    return () => observer.disconnect();
  }, [draw]);

  const spotAt = (event: { clientX: number; clientY: number }): Spot | null => {
    const place = canvas.current!.getBoundingClientRect();
    return nearestSpot(layout.current.spots, event.clientX - place.left, event.clientY - place.top);
  };
  const point = (spot: Spot | null) => {
    const key = spot?.item.key ?? null;
    if (key === hovered.current) return;
    hovered.current = key;
    setHover(spot);
    draw();
  };

  const zone = hover ? zoneOf(hover.at) : null;
  const pastMiddle = hover !== null && hover.x > width / 2;
  return (
    <div ref={box} className="relative w-full min-w-0">
      <canvas
        ref={canvas}
        data-testid="rotation-chart"
        role="img"
        aria-label="Rotation chart. The same figures are in the table."
        style={{ width: "100%", height }}
        className={hover ? "block cursor-pointer" : "block"}
        onPointerMove={(event) => point(spotAt(event))}
        onPointerLeave={() => point(null)}
        onClick={(event) => {
          const key = spotAt(event)?.item.key ?? null;
          onPick(key === picked ? null : key);
        }}
      />
      {hover && zone ? (
        <div
          data-testid="rotation-hover"
          className="pointer-events-none absolute z-10 max-w-[16rem] rounded-md border border-border bg-popover px-2.5 py-1.5 text-[12px] text-popover-foreground shadow-lg"
          style={{ top: Math.max(4, hover.y - 76), ...(pastMiddle ? { right: width - hover.x + 12 } : { left: hover.x + 12 }) }}
        >
          <p className="font-semibold">{hover.item.ticker ? `${hover.item.ticker} · ${hover.item.name}` : hover.item.name}</p>
          <p>
            {zone}: {ZONE_WORDS[zone].toLowerCase()}
          </p>
          <p className="tabular-nums">
            Strength {signed(hover.at.strength)}%, two-week change {signed(hover.at.change)} points
          </p>
        </div>
      ) : null}
    </div>
  );
});
