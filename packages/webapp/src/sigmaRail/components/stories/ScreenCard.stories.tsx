import { MemoryRouter } from "react-router-dom";
import type { ScreenSparklinePoint } from "../../api/screens";
import "../../index.css";
import { MiniSparklineCard } from "../workbench/MiniSparklineCard";

/*
 * The Screener's chart card with the backtest verdict (#1197, item 5): Included, Excluded (dimmed)
 * and no verdict, which is how the Screener's grid shows every card. The words are the results
 * table's Included column. Tickers, prices and price lines are made up for the story.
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
    row: { ticker: "INTC", company_name: "Intel Corp", close: 22.71, rs_rating: 31, stage_code: "4" },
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

function Frame({ children, width }: { children: React.ReactNode; width?: number }) {
  return (
    <MemoryRouter>
      <div className="bg-surface p-4 text-ink" style={width ? { width } : undefined}>
        {children}
      </div>
    </MemoryRouter>
  );
}

export default {
  title: "SigmaRail/Screener/Chart card verdict",
  parameters: { layout: "fullscreen" },
};

/** The three states side by side, in the Screener's own grid. */
export const AllStates = () => (
  <Frame>
    <div data-testid="screen-cards" className="grid gap-2" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 180px), 1fr))", maxWidth: 640 }}>
      {CARDS.map((card, index) => (
        <div key={card.state} className="flex flex-col gap-1">
          <span className="text-[11px] font-semibold text-ink-muted">{card.state}</span>
          <Card index={index} />
        </div>
      ))}
    </div>
  </Frame>
);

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
