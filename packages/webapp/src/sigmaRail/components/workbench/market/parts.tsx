import type { ReactNode } from "react";
import { Button } from "@sb/webapp-core/components/ui/button";
import { Card } from "@sb/webapp-core/components/ui/card";
import { formatDate } from "../../../lib/format";
import { DIRECTION, READINGS_ABOUT } from "../../../market/signals";
import { signed } from "../../../market/words";
import { About } from "../../About";
import type { GridColumn } from "../../DataTable";
import { PanelState, panelStatus, type QueryState } from "../../PanelState";
import { Signal, SIGNAL_WORD, type SignalTone } from "../../Signal";

/** The sentence at the top of a tab, and what it rests on. A title that changes in place gives its longest one as `room`, so nothing below it moves. */
export function Lead({ title, room, children }: { title: ReactNode; room?: string; children?: ReactNode }) {
  return (
    <Card data-testid="market-lead" className="space-y-1 px-4 py-3 shadow-none">
      <h2
        data-room={room}
        className={`text-base font-semibold leading-snug text-heading sm:text-lg ${room ? "grid before:invisible before:content-[attr(data-room)] before:[grid-area:1/1]" : ""}`}
      >
        {room ? <span className="[grid-area:1/1]">{title}</span> : title}
      </h2>
      {children}
    </Card>
  );
}

export function CardTitle({ title, note, children }: { title: ReactNode; note?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b px-3 py-1.5">
      <h3 className="text-[13px] font-semibold text-heading">{title}</h3>
      {note ? <span className="text-[11px] text-ink-muted">{note}</span> : null}
      {children}
    </div>
  );
}

/** What a chart shows now, in words, above it. */
export function Statement({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className="px-3 pt-2">
      <p className="text-[13px] font-semibold text-ink">{title}</p>
      {children ? <div className="text-[12px] text-ink-muted">{children}</div> : null}
    </div>
  );
}

/** A figure's reading: the word, what it favors and the threshold it was read against. `first` adds the page's "?". */
export function Reading({ tone, of, threshold, first = false }: { tone: SignalTone; of?: string; threshold: string; first?: boolean }) {
  return (
    <div data-testid="market-reading" className="flex flex-wrap items-center gap-x-1.5 text-[12px]">
      {of ? <span className="text-ink-muted">{of}:</span> : null}
      <Signal tone={tone} />
      {DIRECTION[tone] ? <span className="text-ink">{DIRECTION[tone]}</span> : null}
      {first ? <About what="these readings">{READINGS_ABOUT}</About> : null}
      <span className="basis-full text-[11px] text-ink-muted">{threshold}</span>
    </div>
  );
}

/** What a zone or a state reads as and favors, said once where it is explained; elsewhere its name and icon stand alone. */
export function StateReading({ tone, name }: { tone: SignalTone; name: string }) {
  return (
    <span className="flex flex-wrap items-center gap-x-1.5 text-[12px]">
      <Signal tone={tone}>
        {name}: {SIGNAL_WORD[tone]}
      </Signal>
      <span className="text-ink">{DIRECTION[tone]}.</span>
    </span>
  );
}

export function Toggle<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: ReadonlyArray<readonly [T, string]>; onChange: (value: T) => void }) {
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label={label}>
      {options.map(([id, text]) => (
        <Button key={id} type="button" size="sm" variant={id === value ? "secondary" : "ghost"} aria-pressed={id === value} onClick={() => onChange(id)}>
          {text}
        </Button>
      ))}
    </div>
  );
}

/** What a query answered, or why there is nothing to draw yet, in one card's body. */
export function Loaded<T>({ query, what, empty, children }: { query: QueryState<T>; what: string; empty?: (data: T) => string | null; children: (data: T) => ReactNode }) {
  const status = panelStatus(query, {
    what,
    empty: (data) => {
      const text = empty?.(data);
      return text ? { text } : null;
    },
  });
  if (status.kind === "ready" && query.data !== undefined) return <>{children(query.data)}</>;
  return (
    <div className="px-3 py-2">
      <PanelState size="inline" status={status} />
    </div>
  );
}

/** Said when a tab's figures are for an earlier session than the one chosen. */
export function SessionNote({ asOf, read, testId }: { asOf: string; read: string | null | undefined; testId?: string }) {
  if (!read || read === asOf) return null;
  return (
    <p data-testid={testId} className="text-xs text-ink-muted">
      No figures are stored for {formatDate(asOf)}. These are for {formatDate(read)}, the latest session before it.
    </p>
  );
}

/** A name that opens or picks something on this page. */
export function NameButton({ onClick, pressed, children }: { onClick: () => void; pressed?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={(event) => {
        // The row around it reacts to a click too.
        event.stopPropagation();
        onClick();
      }}
      className="rounded-sm text-left font-medium text-ink underline decoration-line underline-offset-2 hover:decoration-current focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1"
    >
      {children}
    </button>
  );
}

/** A change, with its sign and its color; the sign carries the meaning. */
export function Change({ value, digits = 1, unit = "" }: { value: number | null | undefined; digits?: number; unit?: string }) {
  const rounded = value == null ? 0 : Number(value.toFixed(digits));
  const color = rounded > 0 ? "text-positive" : rounded < 0 ? "text-negative" : "text-ink-muted";
  return <span className={`tabular-nums ${color}`}>{`${signed(value, digits)}${value == null ? "" : unit}`}</span>;
}

/** The columns of a table that also fits a phone: there, headers wrap and cells sit closer together. */
export function fitPhone<T>(columns: GridColumn<T>[]): GridColumn<T>[] {
  return columns.map((column) => ({
    ...column,
    headerClass: `whitespace-normal px-1.5 tracking-normal sm:whitespace-nowrap sm:px-2.5 sm:tracking-wider ${column.headerClass ?? ""}`,
    cellClass: `px-1.5 sm:px-2.5 ${column.cellClass ?? ""}`,
  }));
}
