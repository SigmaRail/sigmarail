import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchSavedScreens } from "../../api/screens";
import { fetchStrategyExamples, type StrategyExample } from "../../api/strategyExamples";
import { validateV3Document } from "../../api/strategyV3";
import { readLastStrategy } from "../../lib/lastStrategy";
import { formatDateTime } from "../../lib/format";
import { SECTION_NAMES as TAB_NAMES } from "../../tabs/tabModel";
import { SpecLibraryModal } from "../workbench/SpecLibraryModal";
import { ChooseScreenDialog, type ScreenChoices } from "./ChooseScreenDialog";
import { ExampleReadView, type ExampleSentences } from "./ExampleReadView";
import { HowToBegin, type ExamplesState } from "./HowToBegin";
import { focusIsLost, focusPage } from "./focusReturn";
import { NameCopyDialog } from "./NameCopyDialog";
import { isScreenQuery } from "./screenDocument";
import type { V3Document, V3Query } from "./v3Document";
import type { KeptDraft } from "./v3Draft";

export type StrategiesLandingProps = {
  /** Open a saved strategy; `replace` when Strategies reopens the last one, so Back skips this page. */
  onOpen: (irId: string, options?: { replace?: boolean }) => void;
  /** "New strategy" asked for this page: it is shown even when there is a last strategy to reopen. */
  choosing?: boolean;
  /** The example the address asks to read, by id. */
  readingId?: string | null;
  /** Read an example, or with null go back to all the ways to begin. */
  onRead: (exampleId: string | null) => void;
  /** The never-saved draft waiting, read as the page is drawn. */
  draft: KeptDraft | null;
  /** Whether `draft` is settled: false until the editor this page replaces has kept its last edits. */
  draftKnown: boolean;
  /** Open the waiting draft in the editor. */
  onContinue: () => void;
  /** Runs `then` once nothing stands in its way: at once, or when the person agrees to discard the waiting draft. */
  beforeReplacingDraft: (from: "copy" | "blank", then: () => void) => void;
  /** Open this document as a new, never-saved draft, in place of any that waited. */
  onOpenCopy: (doc: V3Document) => void;
  /** Start a new draft from a saved screen: its query and its name. */
  onUseScreen: (query: V3Query, name: string) => void;
  onOpenScreener: () => void;
  /** Start a new blank draft, in place of any that waited. */
  onStartBlank: () => void;
};

/**
 * Strategies with no strategy in the address (#715 C1) reopens the strategy last opened in this
 * browser. With none, when a never-saved draft waits (#1402), or when "New strategy" asked, it is
 * "How do you want to begin?" (#431): the draft, the served examples (#671), a saved screen, or
 * blank. Nothing is created until one is chosen.
 */
export function StrategiesLanding({
  onOpen,
  choosing = false,
  readingId = null,
  onRead,
  draft,
  draftKnown,
  onContinue,
  beforeReplacingDraft,
  onOpenCopy,
  onUseScreen,
  onOpenScreener,
  onStartBlank,
}: StrategiesLandingProps) {
  // Decided once each time the address is reached: a draft answered for while the page is open
  // doesn't send the person to the last strategy.
  const decided = useRef<{ choosing: boolean; last: string | null } | null>(null);
  if ((choosing || draftKnown) && decided.current?.choosing !== choosing) {
    decided.current = { choosing, last: choosing || draft ? null : readLastStrategy() };
  }
  const last = decided.current?.last ?? null;
  const reopening = !choosing && (!draftKnown || last !== null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [copying, setCopying] = useState<StrategyExample | null>(null);
  const [screensOpen, setScreensOpen] = useState(false);

  useEffect(() => {
    if (last) onOpen(last, { replace: true });
  }, [last, onOpen]);

  // Back from an example, by its button or the browser's Back: its "Read it" has focus (#1402).
  const lastRead = useRef(readingId);
  useEffect(() => {
    if (readingId) lastRead.current = readingId;
    else if (lastRead.current) {
      if (focusIsLost()) focusPage(`read:${lastRead.current}`);
      lastRead.current = null;
    }
  }, [readingId]);

  const examplesQuery = useQuery({ queryKey: ["strategy-examples"], queryFn: fetchStrategyExamples, enabled: !reopening, retry: false });
  const examples: ExamplesState = examplesQuery.data
    ? { state: "ready", examples: examplesQuery.data }
    : examplesQuery.isError
      ? { state: "failed", onRetry: () => void examplesQuery.refetch() }
      : { state: "loading" };
  const reading = (readingId && examplesQuery.data?.find((example) => example.id === readingId)) || null;

  // The page that came up for "New strategy" or "Read it" takes focus at its heading, once, and
  // only if the control that asked for it is gone (#1412). After the Back effect, which has the say on Back.
  const arrived = reopening ? null : readingId ? reading && `read:${readingId}` : choosing ? "begin" : null;
  useEffect(() => {
    if (arrived && focusIsLost()) focusPage();
  }, [arrived]);

  const sentencesQuery = useQuery({
    queryKey: ["strategy-example-sentences", reading?.id],
    queryFn: () => validateV3Document(reading!.document),
    enabled: Boolean(reading),
    retry: false,
  });
  const sentences: ExampleSentences = sentencesQuery.data
    ? { state: "ready", described: sentencesQuery.data }
    : sentencesQuery.isError
      ? { state: "failed", onRetry: () => void sentencesQuery.refetch() }
      : { state: "loading" };

  // Asked for when the dialog first opens, and again each time it opens after a failure.
  const screensQuery = useQuery({ queryKey: ["begin-saved-screens"], queryFn: fetchSavedScreens, enabled: screensOpen, retry: false });
  const screens: ScreenChoices = screensQuery.data
    ? {
        state: "ready",
        screens: screensQuery.data.screens.flatMap((screen) =>
          !screen.is_system && isScreenQuery(screen.spec) ? [{ id: String(screen.id), name: screen.name, query: screen.spec }] : [],
        ),
      }
    : screensQuery.isError && !screensQuery.isFetching
      ? { state: "failed", onRetry: () => void screensQuery.refetch() }
      : { state: "loading" };

  // The page's one first heading while the last strategy is reopened; the two views below have their own.
  if (reopening) return <h1 className="sr-only">{TAB_NAMES.compose}</h1>;
  const copy = (example: StrategyExample) => beforeReplacingDraft("copy", () => setCopying(example));
  return (
    <>
      {reading ? (
        <ExampleReadView example={reading} sentences={sentences} onBack={() => onRead(null)} onCopy={() => copy(reading)} />
      ) : (
        <HowToBegin
          // An example the address names is read once the examples arrive; until then the page says they are loading.
          examples={examples}
          draft={draft ? { name: draft.doc.name?.trim() || "Untitled strategy", lastChanged: formatDateTime(draft.savedAt ?? "") } : null}
          onContinue={onContinue}
          onOpenSaved={() => setLibraryOpen(true)}
          onRead={(example) => onRead(example.id)}
          onCopy={copy}
          onChooseScreen={() => setScreensOpen(true)}
          onStartBlank={() => beforeReplacingDraft("blank", onStartBlank)}
        />
      )}
      <NameCopyDialog
        sourceName={copying?.name ?? null}
        openedBy={copying ? `copy:${copying.id}` : undefined}
        onCancel={() => setCopying(null)}
        onCreate={(name) => {
          const example = copying!;
          setCopying(null);
          // The example's own document, renamed: the same rules and settings, nothing added.
          onOpenCopy({ ...example.document, name });
        }}
      />
      <ChooseScreenDialog
        open={screensOpen}
        choices={screens}
        onCancel={() => setScreensOpen(false)}
        onOpenScreener={() => {
          setScreensOpen(false);
          onOpenScreener();
        }}
        onUse={(screen) => {
          setScreensOpen(false);
          onUseScreen(screen.query, screen.name);
        }}
      />
      <SpecLibraryModal
        isOpen={libraryOpen}
        onClose={() => setLibraryOpen(false)}
        onSelectSpec={(spec) => {
          if (spec.ir_id && spec.schema_status === "v3" && !spec.catalog_template_id) onOpen(spec.ir_id);
        }}
      />
    </>
  );
}
