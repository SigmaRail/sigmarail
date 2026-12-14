import { MemoryRouter } from "react-router-dom";
import type { ScreenSparklinePoint } from "../../api/screens";
import "../../index.css";
import { MiniSparklineCard } from "../workbench/MiniSparklineCard";

/*
 * The Screener's chart card with the backtest verdict (#1197, item 5): Included, Excluded (dimmed)
 * and no verdict, which is how the Screener's grid shows every card. The words are the results
 * table's Included column. An excluded card dims its body only; the header and its chip stay readable.
 * AllStates sets the grid's narrowest column (180 px) with a five-letter ticker on the excluded card.
 * Prices and price lines are made up for the story.
 */

const SESSION = "2025-03-31";
const FROM = { kind: "strategy" as const, id: "minervini-trend-template-leaders", revision: "3f2a91c0b7aa" };

function weekly(start: number, steps: number[]): ScreenSparklinePoint[] {
  let close = start;
  return steps.map((step, i) => {
    close = Math.round(close * (1 + step) * 100) / 100;
    const day = new Date(Date.UTC(2024, 3, 5 + i * 7)).toISOString().slice(0, 10);
    return { date: day, close };
  });
}

const UP = [0.02, 0.01, -0.01, 0.03, 0.02, 0.0, 0.04, -0.02, 0.03, 0.02, 0.01, 0.03, -0.01, 0.02, 0.04, 0.01];
const DOWN = [-0.02, 0.01, -0.03, -0.01, 0.02, -0.04, -0.02, 0.01, -0.03, -0.02, 0.0, -0.01, -0.03, 0.01, -0.02, -0.01];

const CARDS = [
  {
    state: "Included",
    verdict: true,
    row: { ticker: "NVDA", company_name: "NVIDIA Corp", close: 108.38, rs_rating: 94, stage_code: "2A" },
    sparkline: weekly(80, UP),
  },
  {
    state: "Excluded",
    verdict: false,
    row: { ticker: "GOOGL", company_name: "Alphabet Inc Class A", close: 154.33, rs_rating: 31, stage_code: "4" },
    sparkline: weekly(31, DOWN),
  },
  {
    state: "No verdict",
    verdict: null,
    row: { ticker: "ANET", company_name: "Arista Networks", close: 77.48, rs_rating: 82, stage_code: "2B" },
    sparkline: weekly(60, UP),
  },
] as const;

function Card({ index }: { index: number }) {
  const { row, sparkline, verdict } = CARDS[index];
  return (
    <MiniSparklineCard
      row={row}
      rank={index + 1}
      sparkline={[...sparkline]}
      verdict={verdict}
      onClick={() => {}}
      tickerLink={{ asOf: SESSION, from: FROM, title: `${row.ticker} summary for ${SESSION}; open in a new tab for the full chart`, onOpen: () => {} }}
      absent={{ price: null, rating: null }}
    />
  );
}

function Frame({ children, width, dark = false }: { children: React.ReactNode; width?: number; dark?: boolean }) {
  return (
    <MemoryRouter>
      <div className={`${dark ? "dark " : ""}bg-surface p-4 text-ink`} style={width ? { width } : undefined}>
        {children}
      </div>
    </MemoryRouter>
  );
}

export default {
  title: "SigmaRail/Screener/Chart card verdict",
  parameters: { layout: "fullscreen" },
};

/** Three 180 px columns and two 8 px gaps: the Screener's grid at its narrowest column. */
const NARROWEST = 3 * 180 + 2 * 8;

function States({ dark = false }: { dark?: boolean }) {
  return (
    <Frame dark={dark}>
      <div data-testid="screen-cards" className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))", width: NARROWEST }}>
        {CARDS.map((card, index) => (
          <div key={card.state} className="flex flex-col gap-1">
            <span className="text-[11px] font-semibold text-ink-muted">{card.state}</span>
            <Card index={index} />
          </div>
        ))}
      </div>
    </Frame>
  );
}

/** The three states side by side, in the Screener's own grid at its narrowest column. */
export const AllStates = () => <States />;

/** The same, in the dark theme. */
export const AllStatesDark = () => <States dark />;
AllStatesDark.globals = { theme: "dark" };

export const Included = () => (
  <Frame width={220}>
    <Card index={0} />
  </Frame>
);

export const Excluded = () => (
  <Frame width={220}>
    <Card index={1} />
  </Frame>
);

/** No verdict: the card as the Screener's grid shows it today, with no mark and no dimming. */
export const NoVerdict = () => (
  <Frame width={220}>
    <Card index={2} />
  </Frame>
);
