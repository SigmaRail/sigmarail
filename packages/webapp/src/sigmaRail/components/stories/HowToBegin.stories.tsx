import "../../index.css";
import describedExpressionsJson from "../../../../../sigmarail-spec/tests/fixtures/editing/describe-expressions.json";
import describedRulesJson from "../../../../../sigmarail-spec/tests/fixtures/editing/describe-rules.json";
import etfJson from "../../../../../sigmarail-spec/examples/v3/etf-momentum-rotation.json";
import leadersJson from "../../../../../sigmarail-spec/examples/v3/liquid-rs-leaders.json";
import manifestJson from "../../../../../sigmarail-spec/examples/v3/manifest.json";
import pullbackJson from "../../../../../sigmarail-spec/examples/v3/pullback-in-uptrend.json";
import spyJson from "../../../../../sigmarail-spec/examples/v3/spy-buy-and-hold.json";
import breakoutJson from "../../../../../sigmarail-spec/examples/v3/trend-template-breakout.json";
import type { ReactNode } from "react";
import type { StrategyExample } from "../../api/strategyExamples";
import { ChooseScreenDialog, type ScreenChoices } from "../strategyV3/ChooseScreenDialog";
import { inStudioOrder } from "../strategyV3/exampleCards";
import { ExampleReadView, type ExampleSentences } from "../strategyV3/ExampleReadView";
import { HowToBegin, type HowToBeginProps } from "../strategyV3/HowToBegin";
import { NameCopyDialog } from "../strategyV3/NameCopyDialog";
import type { V3Document, V3Query } from "../strategyV3/v3Document";

/*
 * "How do you want to begin?" (#431, #671): the page in each state it can be in, the page that
 * reads one example, and the two dialogs. The examples, their descriptions and their sentences
 * are the Spec's own files. The viewport menu holds the sizes it is checked at; the buttons do
 * nothing here.
 */

type Theme = "light" | "dark";
const nothing = () => {};

const DOCUMENTS: Record<string, unknown> = {
  "spy-buy-and-hold": spyJson,
  "etf-momentum-rotation": etfJson,
  "liquid-rs-leaders": leadersJson,
  "pullback-in-uptrend": pullbackJson,
  "trend-template-breakout": breakoutJson,
};
const EXAMPLES: StrategyExample[] = inStudioOrder(
  (manifestJson as { examples: Array<{ id: string; description: string }> }).examples
    .filter((example) => example.id in DOCUMENTS)
    .map((example) => {
      const document = DOCUMENTS[example.id] as V3Document;
      return { id: example.id, name: document.name, description: example.description, document };
    }),
);
const BREAKOUT = EXAMPLES.find((example) => example.id === "trend-template-breakout")!;
const described = (id: string) => ({
  rules: (describedRulesJson as unknown as Record<string, Record<string, string>>)[id] ?? {},
  expressions: (describedExpressionsJson as unknown as Record<string, Record<string, string>>)[id] ?? {},
});

const LONG_NAME =
  "Breakouts above the 50-day high with rising volume, a tight base and an earnings surprise, second attempt, no biotech";

const globals = (theme: Theme, viewport?: string) => ({ theme, ...(viewport ? { viewport: { value: viewport } } : {}) });
const frame = (children: ReactNode) => <div className="flex min-h-screen flex-col bg-surface">{children}</div>;

const page = (props: Partial<HowToBeginProps>, theme: Theme = "light", viewport?: string) => ({
  render: () =>
    frame(
      <HowToBegin
        examples={{ state: "ready", examples: EXAMPLES }}
        draft={null}
        onContinue={nothing}
        onOpenSaved={nothing}
        onRead={nothing}
        onCopy={nothing}
        onChooseScreen={nothing}
        onStartBlank={nothing}
        {...props}
      />,
    ),
  globals: globals(theme, viewport),
});

const reading = (example: StrategyExample, sentences: ExampleSentences, theme: Theme = "light", viewport?: string) => ({
  render: () => frame(<ExampleReadView example={example} sentences={sentences} onBack={nothing} onCopy={nothing} />),
  globals: globals(theme, viewport),
});

const naming = (exampleName: string, theme: Theme = "light", viewport?: string) => ({
  render: () => frame(<NameCopyDialog exampleName={exampleName} onCreate={nothing} onCancel={nothing} />),
  globals: globals(theme, viewport),
});

const choosing = (choices: ScreenChoices, theme: Theme = "light", viewport?: string) => ({
  render: () => frame(<ChooseScreenDialog open choices={choices} onUse={nothing} onOpenScreener={nothing} onCancel={nothing} />),
  globals: globals(theme, viewport),
});

const size = (name: string, width: number, height: number) => ({
  name,
  styles: { width: `${width}px`, height: `${height}px` },
});

export default {
  title: "SigmaRail/How to begin",
  parameters: {
    layout: "fullscreen",
    viewport: {
      options: {
        phone: size("Phone 390×844", 390, 844),
        portrait: size("Tablet 768×1024", 768, 1024),
        landscape: size("Tablet 1024×768", 1024, 768),
        desktop: size("Desktop 1440×900", 1440, 900),
      },
    },
  },
};

const DRAFT = { name: "Breakout 50", lastChanged: "7 Dec 2026, 09:05" };
const QUERY = BREAKOUT.document.universe.query as V3Query;
const SCREENS: ScreenChoices = {
  state: "ready",
  screens: [
    { id: "1", name: "Leaders above 80", query: QUERY },
    { id: "2", name: "New highs on volume", query: QUERY },
    { id: "3", name: LONG_NAME, query: QUERY },
  ],
};

export const Page = page({});
export const PageDark = page({}, "dark");
export const PageDesktop = page({}, "light", "desktop");
export const PageDesktopDark = page({}, "dark", "desktop");
export const PageLandscape = page({}, "light", "landscape");
export const PagePortrait = page({}, "light", "portrait");
export const PagePortraitDark = page({}, "dark", "portrait");
export const PagePhone = page({}, "light", "phone");

export const DraftWaiting = page({ draft: DRAFT });
export const DraftWaitingDark = page({ draft: DRAFT }, "dark");
export const DraftWaitingLongName = page({ draft: { ...DRAFT, name: LONG_NAME } }, "light", "portrait");

export const ExamplesLoading = page({ examples: { state: "loading" } });
export const ExamplesLoadingDark = page({ examples: { state: "loading" } }, "dark");
export const ExamplesFailed = page({ examples: { state: "failed", onRetry: nothing } });
export const ExamplesFailedDark = page({ examples: { state: "failed", onRetry: nothing } }, "dark");

export const ReadExample = reading(BREAKOUT, { state: "ready", described: described(BREAKOUT.id) });
export const ReadExampleDark = reading(BREAKOUT, { state: "ready", described: described(BREAKOUT.id) }, "dark");
export const ReadExamplePortrait = reading(BREAKOUT, { state: "ready", described: described(BREAKOUT.id) }, "light", "portrait");
export const ReadExampleFewRules = reading(EXAMPLES.at(-1)!, { state: "ready", described: described(EXAMPLES.at(-1)!.id) });
export const ReadExampleLoading = reading(BREAKOUT, { state: "loading" });
export const ReadExampleFailed = reading(BREAKOUT, { state: "failed", onRetry: nothing });
export const ReadExampleFailedDark = reading(BREAKOUT, { state: "failed", onRetry: nothing }, "dark");

export const NameYourCopy = naming(BREAKOUT.name);
export const NameYourCopyDark = naming(BREAKOUT.name, "dark");
export const NameYourCopyPhone = naming(BREAKOUT.name, "light", "phone");

export const ChooseAScreen = choosing(SCREENS);
export const ChooseAScreenDark = choosing(SCREENS, "dark");
export const ChooseAScreenPhone = choosing(SCREENS, "light", "phone");
export const ChooseAScreenNone = choosing({ state: "ready", screens: [] });
export const ChooseAScreenNoneDark = choosing({ state: "ready", screens: [] }, "dark");
export const ChooseAScreenLoading = choosing({ state: "loading" });
export const ChooseAScreenFailed = choosing({ state: "failed", onRetry: nothing });
export const ChooseAScreenFailedDark = choosing({ state: "failed", onRetry: nothing }, "dark");
