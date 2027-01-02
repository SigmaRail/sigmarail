/** The pieces every Dashboard and Accounts part is built from (issue 1654). */

import type { ReactNode, RefObject } from "react";
import { Card } from "@sb/webapp-core/components/ui/card";
import { About } from "../components/About";

export type Heading = RefObject<HTMLHeadingElement | null>;

/** A fact that is not known, in a table cell. */
export const UNKNOWN_CELL = "Unknown";

/** A table that is only read: no column menu, no density and no sorting. */
export const TABLE = { showColumnToggle: false, showDensityToggle: false, persistColumns: false, enableSorting: false } as const;

/** One part of the page. A quiet part is drawn fainter, under the parts that matter more. */
export function Part({ title, description, quiet = false, testId, heading, children }: { title: string; description?: ReactNode; quiet?: boolean; testId: string; heading?: Heading; children: ReactNode }) {
  return (
    <Card data-testid={testId} className={`overflow-hidden p-0 shadow-none ${quiet ? "opacity-70" : ""}`}>
      <div className="flex flex-wrap items-center gap-x-1.5 border-b px-3 py-1">
        <h3 ref={heading} tabIndex={heading ? -1 : undefined} data-testid={heading ? "opened-heading" : undefined} className="text-[13px] outline-none font-semibold text-heading">
          {title}
        </h3>
        {description ? <About what={title}>{description}</About> : null}
      </div>
      {children}
    </Card>
  );
}

/** A part with one sentence and nothing else to show: a line, not a card. */
export const PartLine = ({ title, testId, children }: { title: string; testId: string; children: ReactNode }) => (
  <div data-testid={testId} className="flex flex-wrap items-center gap-x-2 gap-y-1 px-1 text-[12px]">
    <h3 className="font-semibold text-heading">{title}</h3>
    {children}
  </div>
);

export const Said = ({ children }: { children: ReactNode }) => <span className="text-ink-muted">{children}</span>;
