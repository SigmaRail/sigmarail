import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@sb/webapp-core/components/ui/table";
import { cn } from "@sb/webapp-core/lib/utils";
import { Fragment } from "react";

import { NotYetAvailable, ShownFigure, type Shown } from "./figures";

/** `null` is a fact that doesn't exist, such as an industry return over 5 days: the cell is blank. */
export type FigureRow = {
  label: string;
  cells: (Shown | null)[];
  format: (value: number) => string;
  /** Colour gains and losses. */
  tone?: boolean;
};

/**
 * The rows a column's single "Not yet available" cell covers, when no fact in it can be shown.
 * One missing fact alone keeps its own cell.
 */
export function missingSpan(rows: FigureRow[], column: number): { first: number; count: number } | null {
  const first = rows.findIndex((row) => row.cells[column] !== null);
  if (first < 0) return null;
  const facts = rows.slice(first).map((row) => row.cells[column]);
  if (facts.length < 2 || !facts.every((cell) => cell?.kind === "not_available")) return null;
  return { first, count: facts.length };
}

/** Facts with one figure each, on one line. */
export function FigureLine({ name, rows }: { name: string; rows: FigureRow[] }) {
  return (
    <Table aria-label={name} containerClassName="overflow-visible" className="text-[13px]">
      <TableBody>
        <TableRow className="hover:bg-transparent">
          {rows.map((row, index) => (
            <Fragment key={row.label}>
              <th scope="row" className={cn("py-[2px] pr-2 text-left font-normal leading-[17px] text-ink-muted", index > 0 && "pl-8")}>
                {row.label}
              </th>
              <TableCell className="py-[2px] pl-3 pr-0 text-right leading-[17px] tabular-nums text-ink">
                {row.cells[0] ? <ShownFigure shown={row.cells[0]} format={row.format} tone={row.tone} /> : null}
              </TableCell>
            </Fragment>
          ))}
        </TableRow>
      </TableBody>
    </Table>
  );
}

export function FigureTable({
  name,
  columns,
  beside = false,
  fill = false,
  rows,
}: {
  name: string;
  columns?: string[];
  /** The column names sit on the panel's title line. */
  beside?: boolean;
  /** The rows share the panel's height when the panel next to it is taller. */
  fill?: boolean;
  rows: FigureRow[];
}) {
  const count = rows[0]?.cells.length ?? 0;
  const spans = Array.from({ length: count }, (_, column) => missingSpan(rows, column));
  return (
    <Table aria-label={name} containerClassName={cn("overflow-visible", fill && "flex-1")} className={cn("text-[13px]", beside && "-mt-[25px]", fill && "h-full")}>
      {columns ? (
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="h-auto p-0" />
            {columns.map((column) => (
              <TableHead key={column} scope="col" className={cn("h-auto w-24 py-1 pl-3 pr-0 text-right align-bottom text-[11px] font-medium text-ink-muted", beside && "whitespace-nowrap")}>
                {column}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
      ) : null}
      <TableBody>
        {rows.map((row, index) => (
          <TableRow key={row.label} className="border-line/60 hover:bg-transparent">
            <th scope="row" className="py-[2px] pr-2 text-left font-normal leading-[17px] text-ink-muted">
              {row.label}
            </th>
            {row.cells.map((cell, column) => {
              const span = spans[column];
              if (span && index > span.first) return null;
              const covers = span?.first === index;
              return (
                <TableCell
                  key={column}
                  rowSpan={covers ? span.count : undefined}
                  className={cn("text-right leading-[17px] tabular-nums text-ink", covers ? "h-px w-24 p-0 pl-3" : "py-[2px] pl-3 pr-0")}
                >
                  {covers ? (
                    <NotYetAvailable fill />
                  ) : cell ? (
                    <ShownFigure shown={cell} format={row.format} tone={row.tone} />
                  ) : null}
                </TableCell>
              );
            })}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
