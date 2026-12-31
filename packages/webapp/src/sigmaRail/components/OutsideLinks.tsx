import type { Listing } from "../api/stockSummary";
import { outsideLinks } from "../lib/outsideLinks";

import type { PanelData } from "./stockSnapshot/types";

/** Links to a stock's pages on other sites, on its page and in the builder's quick look (#1441). */
export function OutsideLinks({ ticker, exchange, listing }: { ticker: string; exchange: string | null; listing: PanelData<Listing> }) {
  // A delisted stock has no market links, so none shows until that is known. The line keeps its height.
  if (listing.status === "loading") return <div className="py-0.5 text-[13px]">&nbsp;</div>;
  const failed = listing.status === "failed";
  const links = outsideLinks(ticker, exchange, failed ? null : listing.data);
  if (!links.length) return null;
  return (
    <nav aria-label="Links to other sites" className="flex flex-wrap gap-x-4 text-[13px]">
      <ul className="flex flex-wrap gap-x-4">
        {links.map(({ label, href }) => (
          <li key={label}>
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={`${label} (opens in a new tab)`}
              className="inline-block whitespace-nowrap py-0.5 text-accent hover:underline"
            >
              {label}
            </a>
          </li>
        ))}
      </ul>
      {failed ? <p className="py-0.5 text-ink-muted">The company website and SEC filings links did not load.</p> : null}
    </nav>
  );
}
