import type { MouseEvent, ReactNode } from "react";
import { useGenerateLocalePath } from "@sb/webapp-core/hooks";
import { stockChartPath, type ChartOrigin } from "../routes";
import { useStudioTabs } from "../tabs/studioTabsContext";

/** Prefix a Studio path (with its query) with the current locale. */
export function useLocaleHref(): (path: string) => string {
  const generateLocalePath = useGenerateLocalePath();
  return (path: string) => {
    const queryIndex = path.indexOf("?");
    const pathname = queryIndex >= 0 ? path.slice(0, queryIndex) : path;
    const search = queryIndex >= 0 ? path.slice(queryIndex) : "";
    return `${generateLocalePath(pathname.replace(/^\/+/, ""))}${search}`;
  };
}

/** True for a click the browser should handle itself: a new tab or window, or not the main button. */
export function isNewTabClick(event: MouseEvent): boolean {
  return event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
}

/**
 * A ticker as a real link to its chart (issue #473). A plain click runs `onOpen`, so each
 * view keeps what it did before; command-click, middle-click and the context menu's "Open
 * link in new tab" follow the address, which carries the date and where it came from.
 * In the installed app, where Studio draws its own tabs (#475), command- or control-click
 * and middle-click open the address in a new Studio tab instead (shift as well brings it
 * to the front).
 */
export function TickerLink({
  ticker,
  asOf,
  from,
  onOpen,
  className = "",
  title,
  children,
  "data-testid": testId,
}: {
  ticker: string;
  asOf?: string | null;
  from?: ChartOrigin | null;
  /** What a plain click does; without it a plain click follows the address too. */
  onOpen?: (ticker: string) => void;
  className?: string;
  title?: string;
  children?: ReactNode;
  "data-testid"?: string;
}) {
  const localeHref = useLocaleHref();
  const studioTabs = useStudioTabs();
  const href = localeHref(stockChartPath(ticker, { asOf, from }));
  return (
    <a
      href={href}
      data-testid={testId}
      title={title ?? `Open the ${ticker} chart`}
      className={`font-mono font-bold text-accent hover:underline ${className}`}
      onClick={(event) => {
        // Rows and cards that react to a click of their own don't also get this one.
        event.stopPropagation();
        // In the installed app a new-tab click opens a Studio tab instead of a new app window:
        // command/control-click in the background, with shift (or shift alone) in front.
        if (studioTabs && event.button === 0 && (event.metaKey || event.ctrlKey || event.shiftKey)) {
          event.preventDefault();
          studioTabs.openTab(href, { activate: event.shiftKey });
          return;
        }
        if (!onOpen || isNewTabClick(event)) return;
        event.preventDefault();
        // Safari and touch taps don't focus a clicked link; focus it so a panel it opens can
        // give focus back to it on close (#586).
        event.currentTarget.focus({ preventScroll: true });
        onOpen(ticker);
      }}
      onMouseDown={(event) => {
        // Stops the middle button's autoscroll so its click can open a tab.
        if (studioTabs && event.button === 1) event.preventDefault();
      }}
      onAuxClick={(event) => {
        if (!studioTabs || event.button !== 1) return;
        event.stopPropagation();
        event.preventDefault();
        studioTabs.openTab(href, { activate: false });
      }}
    >
      {children ?? ticker}
    </a>
  );
}
