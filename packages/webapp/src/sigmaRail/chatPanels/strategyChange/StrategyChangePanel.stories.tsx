import { useMemo, useState } from "react";
import "../../index.css";
import { StrategyChangePanel } from "./StrategyChangePanel";
import type { PanelHost, PanelReport } from "./panelHost";
import { SAMPLE_NAME, SAMPLE_REQUEST, sampleHost, type SampleCase } from "./samples";

/*
 * A stand-in for the chat app: the strategy change panel at a phone's width and wider, on sample
 * answers only. Nothing on this page reaches SigmaRail, and nothing is saved anywhere. Stories are
 * not part of the application's build.
 */

/** What to do on the stand-in page to reach a state that needs a click first. */
const TO_SEE: Partial<Record<SampleCase, string>> = {
  answers:
    "Untick the first Alpha change to see a refusal beside the change that needs it. Type 250 as the largest position to see a refusal after an altered value. Untick the Removed change to see a strategy that can be saved but can't run.",
  saveConflict: "Press Save.",
  saveError: "Press Save, then Try again: an error comes back from the save, and the sample strategy was not changed.",
  saveErrorLong: "Press Save, then Try again: the error that comes back is 300 characters with no spaces.",
  saveErrorLanded: "Press Save, then Try again: an error comes back from the save, and the sample strategy holds the changes.",
  saveRefused: "Press Save.",
  saveNoAnswer: "Press Save, then Try again: the sample strategy was not changed.",
  saveLandedUnseen: "Press Save, then Try again: the sample strategy holds the changes.",
  saveLostAndChanged: "Press Save, then Try again: the sample strategy was changed by someone else.",
  saveLostAndNoLongerFits:
    "Press Save, Try again, then Try again on the new version: the sample strategy was changed by someone else, and one change no longer fits.",
  saveLostAndAlreadyIn:
    "Press Save, Try again, then Try again on the new version: the sample strategy was changed by someone else, and already holds every change.",
  saveLostThenNoAnswer: "Press Save, then Try again: the sample gives no answer to either.",
  saveLostThenIncomplete: "Press Save, then Try again: the sample refuses the trial as an incomplete request.",
  saveLostThenRefused:
    "Press Save, Try again, Try again on the new version, then Save: the first save got no answer, and the sample refuses the second.",
  saveLostThenError:
    "Press Save, Try again, Try again on the new version, Save, then Try again: the first save got no answer, and an error comes back from the second.",
  saveLostTwice:
    "Press Save, Try again, Try again on the new version, Save, then Try again: neither save got an answer, and the second was not stored.",
  refusalNamesNoChange: "Untick any change: the sample refuses the rest without naming one of them.",
  saveSlow: "Press Save: the sample answer takes four seconds.",
};

type Entry = { at: number; text: string };

function StandIn({ sample, width }: { sample: SampleCase; width: number }) {
  const [log, setLog] = useState<Entry[]>([]);
  const host = useMemo<PanelHost>(() => {
    const inner = sampleHost(sample);
    const note = (text: string) => setLog((entries) => [...entries, { at: entries.length + 1, text }]);
    return {
      callTool(tool, args) {
        note(`Tool called: ${tool} with ${(args.operations as unknown[]).length} operations, hash ${String(args.expectedHash ?? "none")}`);
        return inner.callTool(tool, args);
      },
      tellAssistant(report: PanelReport) {
        const ticked = `${report.tickedOperations.length} of ${report.proposedOperations} operations ticked`;
        note(`Told the assistant: ${report.status}, ${ticked}`);
      },
    };
  }, [sample]);
  const request =
    sample === "neverSaved"
      ? { ...SAMPLE_REQUEST, irId: null, expectedHash: null, document: { name: SAMPLE_NAME } }
      : SAMPLE_REQUEST;
  return (
    <div className="min-h-screen bg-surface-sunk p-2 text-sm text-ink">
      <p className="mb-2 rounded border border-line bg-warn-soft p-2 font-semibold" data-testid="sample-mark">
        Sample data. This page is a stand-in for a chat app: every answer below is made up, and nothing is sent to
        SigmaRail or saved.
      </p>
      {TO_SEE[sample] ? <p className="mb-2 text-ink-muted">{TO_SEE[sample]}</p> : null}
      <div style={{ width, maxWidth: "100%" }} className="border border-line">
        <StrategyChangePanel key={sample} request={request} host={host} />
      </div>
      <div className="mt-3 text-xs text-ink-muted">
        <p className="font-semibold">What the stand-in was sent (sample)</p>
        <ol className="list-decimal pl-5">
          {log.map((entry) => (
            <li key={entry.at}>{entry.text}</li>
          ))}
        </ol>
      </div>
    </div>
  );
}

export default {
  title: "Chat panels/Strategy changes (sample data)",
  component: StandIn,
  args: { width: 320 },
  argTypes: { width: { control: "inline-radio", options: [320, 375, 480, 768] } },
};

const story = (sample: SampleCase) => ({ args: { sample } });

export const Answers = story("answers");
export const Waiting = story("waiting");
export const TrialGotNoAnswer = story("trialNoAnswer");
export const TrialNotAllowed = story("trialNotAllowed");
export const ProposalRefused = story("proposalRefused");
export const SharedStrategy = story("sharedStrategy");
export const OlderFormat = story("olderFormat");
export const NoSuchStrategy = story("noStrategy");
export const IncompleteRequest = story("incompleteRequest");
export const NothingChanged = story("nothingChanged");
export const TriedOnAVersionThatIsNotSaved = story("neverSaved");
export const NameUnknown = story("nameUnknown");
export const EmptyName = story("emptyName");
export const OneCheckboxForEverything = story("noLinks");
export const ChangedBeforeOpening = story("changedBeforeOpening");
export const ChangedAndNoLongerFits = story("changedAndNoLongerFits");
export const SaveConflict = story("saveConflict");
export const SaveCameBackAsAnError = story("saveError");
export const SaveCameBackAsALongError = story("saveErrorLong");
export const SaveCameBackAsAnErrorAndWasStored = story("saveErrorLanded");
export const SaveRefused = story("saveRefused");
export const SaveGotNoAnswer = story("saveNoAnswer");
export const SaveLandedUnseen = story("saveLandedUnseen");
export const SaveLostAndStrategyChanged = story("saveLostAndChanged");
export const SaveLostAndAChangeNoLongerFits = story("saveLostAndNoLongerFits");
export const SaveLostAndEveryChangeAlreadyIn = story("saveLostAndAlreadyIn");
export const SaveLostThenTrialGotNoAnswer = story("saveLostThenNoAnswer");
export const SaveLostThenTrialRefusedAsIncomplete = story("saveLostThenIncomplete");
export const SaveLostThenLaterSaveRefused = story("saveLostThenRefused");
export const SaveLostThenLaterSaveCameBackAsAnError = story("saveLostThenError");
export const SaveLostTwice = story("saveLostTwice");
export const RefusalNamesNoChange = story("refusalNamesNoChange");
export const LongStrategyName = story("longName");
export const SavingWithADelayedAnswer = story("saveSlow");
