import { Input } from "@sb/webapp-core/components/ui/input";
import { cn } from "@sb/webapp-core/lib/utils";
import { useEffect, useState } from "react";

import { formatDate, formatMoney, MISSING } from "../../lib/format";

import { OutsideLinks } from "../OutsideLinks";

import { CUE, Explain } from "./figures";
import type { Header, Links, Session } from "./types";
import { EXPLAIN, HEADER, sessionGap } from "./words";

const SessionDate = ({ date }: { date: string }) => <span className="ml-auto whitespace-nowrap text-[13px] tabular-nums text-ink-muted">{formatDate(date)}</span>;
const Unknown = () => <Explain text={EXPLAIN.unknown}>{MISSING}</Explain>;

export function SnapshotHeader({
  ticker,
  date,
  session,
  header,
  links,
  earlierDate,
  loading,
  narrow,
  twoLines,
  boxesBeside,
  onTicker,
  onDate,
}: {
  ticker: string;
  /** The chosen date. */
  date: string;
  session: Session | null;
  header: Header | null;
  /** Null when there is no page to show for the ticker. */
  links: Links | null;
  /** The names are today's, so on an earlier session the page says they may have been different. */
  earlierDate: boolean;
  /** The lines still to come keep their height, so nothing below moves when they arrive. */
  loading: boolean;
  /** The price and its date sit beside the ticker, and the name has the next line to itself. */
  narrow: boolean;
  /** The price and boxes always have the second line. */
  twoLines: boolean;
  boxesBeside: boolean;
  onTicker: (ticker: string) => void;
  onDate: (date: string) => void;
}) {
  const gap = session && sessionGap(ticker, session);
  return (
    <header className="flex flex-col gap-2">
      {/* When the name doesn't fit beside them, the price goes under it at the left and the boxes at the right. */}
      <div className="relative flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className={cn("min-w-0 grow-[9999] text-lg font-semibold leading-tight text-heading [overflow-wrap:anywhere]", twoLines && "basis-full")}>
          <span className="mr-3 font-semibold">{ticker}</span>
          {header ? <span className={cn(narrow && "block pt-1")}>{header.company ?? <Unknown />}</span> : null}
          {loading && narrow ? <span className="block pt-1">&nbsp;</span> : null}
        </h1>
        <div className={cn("flex shrink-0", narrow ? "absolute right-0 top-0 items-baseline gap-2" : "grow items-center justify-between gap-4")}>
          {header ? (
            <span data-testid="price" className="text-lg font-semibold leading-tight tabular-nums text-ink">
              {header.priceUsd === null ? <Unknown /> : formatMoney(header.priceUsd, { digits: 2 })}
            </span>
          ) : null}
          {session && narrow ? <SessionDate date={session.date} /> : null}
          {boxesBeside ? <Boxes ticker={ticker} date={date} onTicker={onTicker} onDate={onDate} /> : null}
        </div>
      </div>
      {header || session ? (
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 text-[13px] text-ink-muted">
          <span className="min-w-0">
            {header ? <Path parts={[header.sector, header.industry, header.exchange]} earlierDate={earlierDate} /> : null}
          </span>
          {session && !narrow ? <SessionDate date={session.date} /> : null}
        </div>
      ) : loading ? (
        <div className="text-[13px]">&nbsp;</div>
      ) : null}
      {links ? <OutsideLinks ticker={ticker} exchange={links.exchange} listing={links.listing} /> : null}
      {boxesBeside ? null : <Boxes ticker={ticker} date={date} onTicker={onTicker} onDate={onDate} spread />}
      {gap ? (
        <p role="status" className="text-right text-[13px] text-ink">
          {gap}
        </p>
      ) : null}
    </header>
  );
}

/** The known parts beside each other share one explanation; an unknown part keeps its own dash. */
function Path({ parts, earlierDate }: { parts: (string | null)[]; earlierDate: boolean }) {
  const groups = parts.reduce<(string | null)[]>((done, part) => {
    const last = done[done.length - 1];
    return part && last ? [...done.slice(0, -1), `${last} > ${part}`] : [...done, part];
  }, []);
  return groups.map((group, index) => (
    <span key={index}>
      {index > 0 ? " > " : null}
      {group === null ? (
        <Unknown />
      ) : earlierDate ? (
        <Explain text={EXPLAIN.names_then} className={cn(CUE, "text-left")}>
          {group}
        </Explain>
      ) : (
        group
      )}
    </span>
  ));
}

function Boxes({
  ticker,
  date,
  onTicker,
  onDate,
  spread = false,
}: {
  ticker: string;
  date: string;
  onTicker: (ticker: string) => void;
  onDate: (date: string) => void;
  spread?: boolean;
}) {
  const [typed, setTyped] = useState(ticker);
  useEffect(() => setTyped(ticker), [ticker]);
  const label = "flex items-center gap-2 text-[13px] text-ink-muted";
  return (
    <form
      className={cn("flex gap-3", spread ? "shrink" : "ml-auto shrink-0")}
      onSubmit={(event) => {
        event.preventDefault();
        const next = typed.trim().toUpperCase();
        if (next) onTicker(next);
      }}
    >
      <label className={cn(label, spread && "min-w-0 flex-1")}>
        {HEADER.ticker}
        <Input value={typed} onChange={(event) => setTyped(event.target.value)} autoComplete="off" spellCheck={false} className={cn("h-11 px-2 uppercase", spread ? "w-full min-w-0" : "w-24")} />
      </label>
      <label className={label}>
        {HEADER.date}
        <Input type="date" value={date} onChange={(event) => event.target.value && onDate(event.target.value)} className="h-11 w-[9.5rem] px-2 tabular-nums dark:[color-scheme:dark]" />
      </label>
    </form>
  );
}
