import { ThemeContext, Themes } from "@sb/webapp-core/providers/themeProvider";
import type { ComponentProps } from "react";
import { MemoryRouter } from "react-router-dom";
import "../../index.css";
import { StockSnapshot } from "../stockSnapshot/StockSnapshot";
import * as pages from "./stockSnapshotFixtures";

/*
 * The stock page (#1344) in each of its states, one copy that fills the window: change the window's
 * width to see the wide and the medium form. FullDataThreeWidths puts the content widths side by
 * side for comparison. The companies are made up; nothing is requested.
 */

const WIDTHS = [1120, 660, 560];

type Page = Omit<ComponentProps<typeof StockSnapshot>, "onTicker" | "onDate" | "onRetry">;

const nothing = () => {};

function Frame({ page, theme, widths }: { page: Page; theme: Themes; widths?: number[] }) {
  const snapshot = <StockSnapshot {...page} chartAccountSettings={false} onTicker={nothing} onDate={nothing} onRetry={nothing} />;
  return (
    <MemoryRouter>
      <ThemeContext.Provider value={{ themeState: { preference: theme, theme }, dispatch: nothing }}>
        <div className="flex min-h-screen flex-col gap-8 bg-surface p-4 text-ink">
          {widths
            ? widths.map((width) => (
                <div key={width} data-testid={`width-${width}`} style={{ width }}>
                  {snapshot}
                </div>
              ))
            : snapshot}
        </div>
      </ThemeContext.Provider>
    </MemoryRouter>
  );
}

const story = (page: Page, widths?: number[]) => ({
  render: (_: unknown, { globals }: { globals: Record<string, unknown> }) => (
    <Frame page={page} theme={globals.theme === "dark" ? Themes.DARK : Themes.LIGHT} widths={widths} />
  ),
});

export default { title: "SigmaRail/Stock page", parameters: { layout: "fullscreen" } };

export const FullData = story(pages.fullData);
export const FullDataDark = { ...story(pages.fullData), globals: { theme: "dark" } };
export const FullDataThreeWidths = story(pages.fullData, WIDTHS);
export const FirstBuild = story(pages.firstBuildPage);
export const LossMakingCompany = story(pages.lossMaking);
export const CashAboveValueAndDebt = story(pages.negativeEv);
export const ShortHistory = story(pages.shortHistory);
export const ShortHistoryAnnual = story({ ...pages.shortHistory, initialTrendView: "annual" });
export const EarlierDate = story(pages.earlierDate);
export const AllPlaceholders = story(pages.placeholders);
export const Loading = story(pages.loading);
export const OnePanelFailed = story(pages.onePanelFailed);
export const WholePageFailed = story(pages.pageFailed);
export const NoSuchTicker = story(pages.noSuchTicker);
export const NoPricesYet = story(pages.noPrices);
export const DateNotLoaded = story(pages.dateNotLoaded);
export const StoppedTrading = story(pages.stoppedTrading);
export const AllLoading = story(pages.allLoading);
export const AllFailed = story(pages.allFailed);
export const ListingFailed = story(pages.listingFailed);
export const Delisted = story(pages.delisted);
export const PreferredShare = story(pages.preferredShare);
export const LongName = story(pages.longName);
