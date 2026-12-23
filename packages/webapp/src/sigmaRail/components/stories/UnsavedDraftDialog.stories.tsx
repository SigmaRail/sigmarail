import "../../index.css";
import { UnsavedDraftDialog, type UnsavedDraftQuestion } from "../strategyV3/UnsavedDraftDialog";

/*
 * The question before a never-saved draft is replaced (#1359), from each of the places that
 * ask it. The viewport menu holds the sizes it is checked at; the choices do nothing here.
 */

const LONG_NAME =
  "Breakouts above the 50-day high with rising volume, a tight base and an earnings surprise, second attempt, no biotech";
const UNBROKEN_NAME = "breakout_50d_high_rising_volume_tight_base_earnings_surprise_second_attempt_without_biotech_names";

const nothing = () => {};

const story = (question: UnsavedDraftQuestion, theme: "light" | "dark" = "light", viewport?: string) => ({
  render: () => (
    <div className="min-h-screen bg-surface">
      <UnsavedDraftDialog question={question} onKeep={nothing} onDiscard={nothing} onUseScreen={nothing} />
    </div>
  ),
  globals: { theme, ...(viewport ? { viewport: { value: viewport } } : {}) },
});

const size = (name: string, width: number, height: number) => ({
  name,
  styles: { width: `${width}px`, height: `${height}px` },
});

export default {
  title: "SigmaRail/Unsaved draft question",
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

const example: UnsavedDraftQuestion = { from: "example", draftName: "Breakout 50" };
const blank: UnsavedDraftQuestion = { from: "blank", draftName: "Breakout 50" };
const screen: UnsavedDraftQuestion = { from: "screen", draftName: "Breakout 50", screenName: "New highs on volume" };

export const WorkedExample = story(example);
export const WorkedExampleDark = story(example, "dark");
export const WorkedExamplePhone = story(example, "light", "phone");
export const WorkedExamplePhoneDark = story(example, "dark", "phone");
export const WorkedExampleLongName = story({ ...example, draftName: LONG_NAME });
export const WorkedExampleLongNameDark = story({ ...example, draftName: LONG_NAME }, "dark");
export const WorkedExampleNoName = story({ ...example, draftName: "" });
export const WorkedExampleNoNameDark = story({ ...example, draftName: "" }, "dark");

export const BlankStrategy = story(blank);
export const BlankStrategyDark = story(blank, "dark");
export const BlankStrategyPhone = story(blank, "light", "phone");
export const BlankStrategyPhoneDark = story(blank, "dark", "phone");
export const BlankStrategyLongName = story({ ...blank, draftName: LONG_NAME });
export const BlankStrategyLongNameDark = story({ ...blank, draftName: LONG_NAME }, "dark");
export const BlankStrategyNoName = story({ ...blank, draftName: "" });
export const BlankStrategyNoNameDark = story({ ...blank, draftName: "" }, "dark");

const copy: UnsavedDraftQuestion = { from: "copy", draftName: "Breakout 50" };
export const CopyAndEdit = story(copy);
export const CopyAndEditDark = story(copy, "dark");
export const CopyAndEditPortrait = story(copy, "light", "portrait");
export const CopyAndEditLongNameDark = story({ ...copy, draftName: LONG_NAME }, "dark");

export const UseInStrategy = story(screen);
export const UseInStrategyDark = story(screen, "dark");
export const UseInStrategyPhone = story(screen, "light", "phone");
export const UseInStrategyPhoneDark = story(screen, "dark", "phone");
export const UseInStrategyLongName = story({ ...screen, draftName: LONG_NAME });
export const UseInStrategyLongNameDark = story({ ...screen, draftName: LONG_NAME }, "dark");
export const UseInStrategyNoName = story({ ...screen, draftName: "" });
export const UseInStrategyNoNameDark = story({ ...screen, draftName: "" }, "dark");

/** A name with no spaces to break at, on the narrowest screen. */
export const UnbrokenNamePhone = story({ ...screen, draftName: UNBROKEN_NAME }, "light", "phone");
