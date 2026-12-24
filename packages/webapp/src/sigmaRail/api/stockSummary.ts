/**
 * One stock's facts for one session, for its page (ADR 0069). The first request takes about five
 * years of bars; the whole history is a second request, made only for the chart's "ALL".
 */

import { gql, type SigmaRailStockLinksQuery, type SigmaRailStockPageQuery } from "@sb/webapp-api-client/graphql";
import { print, type DocumentNode } from "graphql/language";

import { getActiveTenantId } from "../lib/tenantRequest";
import { authenticatedFetch } from "./authenticatedFetch";
import { failedResponse, SERVER_UNREADABLE } from "./httpErrors";

const STOCK_PAGE = gql(/* GraphQL */ `
  query SigmaRailStockPage($tenantId: ID!, $ticker: String!, $asOfDate: String) {
    sigmarailStockSummary(tenantId: $tenantId, ticker: $ticker, asOfDate: $asOfDate) {
      ticker
      asOfDate
      requestedAsOfDate
      latestAvailableDate
      latestLoadedDate
      availabilityStatus
      hasEarlierBars
      names {
        companyName
        exchange
        sector
        industry
      }
      listing {
        isdelisted
        companysite
        secfilings
      }
      price {
        close
        sma50d
        sma200d
        high52w
        low52w
        avgVol50d
        atr14Pct
        priceVs52wHigh
      }
      strength {
        perf5d
        perf1m
        perf3m
        perf6m
        perf1y
        rsRating
        industryGroupRank
      }
      ratings {
        technicalRating
        setupQualityRating
        growthRating
        overallScore
      }
      valuation {
        marketcap
        pe
        ps
      }
      growth {
        arqRevenueGrowthYoy
        arqEpsGrowthYoy
        aryRevenueYoyGrowth
        aryEpsGrowthYoy
      }
      restated {
        mrtGrossmargin
        mrtNetmargin
        mrtRoe
        mrtRoic
        mrqDe
      }
      ownership {
        instShrholders
        instShrholdersQoqPct
        instCalendardate
      }
      quarters {
        reportperiod
        datekey
        revenueusd
        epsdilUsd
        grossmargin
        netmargin
      }
      years {
        reportperiod
        datekey
        revenueusd
        epsdilUsd
      }
      bars(sessions: 1260) {
        date
        open
        high
        low
        close
        volume
        sma50d
        sma200d
        ema21d
        spyClose
      }
    }
  }
`);

/** Left without `sessions`, `bars` is the whole history. */
const WHOLE_HISTORY = gql(/* GraphQL */ `
  query SigmaRailStockWholeHistory($tenantId: ID!, $ticker: String!, $asOfDate: String) {
    sigmarailStockSummary(tenantId: $tenantId, ticker: $ticker, asOfDate: $asOfDate) {
      bars {
        date
        open
        high
        low
        close
        volume
        sma50d
        sma200d
        ema21d
        spyClose
      }
    }
  }
`);

/** What the links to other sites need, for a page that has no stock summary of its own. */
const STOCK_LINKS = gql(/* GraphQL */ `
  query SigmaRailStockLinks($tenantId: ID!, $ticker: String!, $asOfDate: String) {
    sigmarailStockSummary(tenantId: $tenantId, ticker: $ticker, asOfDate: $asOfDate) {
      names {
        exchange
      }
      listing {
        isdelisted
        companysite
        secfilings
      }
    }
  }
`);

export type StockSummary = NonNullable<SigmaRailStockPageQuery["sigmarailStockSummary"]>;
export type StockLinks = NonNullable<SigmaRailStockLinksQuery["sigmarailStockSummary"]>;
export type Listing = NonNullable<StockSummary["listing"]>;
export type StockBar = NonNullable<StockSummary["bars"]>[number];

type Asked = { ticker: string; asOfDate: string | null; signal?: AbortSignal };
type Answer = {
  data?: { sigmarailStockSummary?: unknown } | null;
  errors?: { message?: string }[];
};

async function ask(document: DocumentNode, { ticker, asOfDate, signal }: Asked) {
  const tenantId = getActiveTenantId();
  if (!tenantId) throw new Error("No active tenant");
  const response = await authenticatedFetch("/api/graphql/", {
    method: "POST",
    headers: { Accept: "application/json", "Content-Type": "application/json" },
    body: JSON.stringify({ query: print(document), variables: { tenantId, ticker, asOfDate } }),
    signal,
  });
  const payload = (await response.json().catch(() => null)) as Answer | null;
  if (!response.ok) throw failedResponse(response, payload);
  const failure = new Error(payload?.errors?.[0]?.message || SERVER_UNREADABLE);
  if (!payload?.data?.sigmarailStockSummary) throw failure;
  return { summary: payload.data.sigmarailStockSummary, failure };
}

/** On a session, a part is null only when its read failed; a figure nobody knows is null inside it. */
export async function fetchStockSummary(asked: Asked): Promise<StockSummary> {
  return (await ask(STOCK_PAGE, asked)).summary as StockSummary;
}

/** A part is null when its read failed. */
export async function fetchStockLinks(asked: Asked): Promise<StockLinks> {
  return (await ask(STOCK_LINKS, asked)).summary as StockLinks;
}

export async function fetchWholeHistory(asked: Asked): Promise<StockBar[]> {
  const { summary, failure } = await ask(WHOLE_HISTORY, asked);
  const { bars } = summary as Pick<StockSummary, "bars">;
  if (!bars) throw failure;
  return bars;
}
