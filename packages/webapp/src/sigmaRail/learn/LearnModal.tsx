import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { cn } from "../lib/utils";
import { useLearn } from "./LearnProvider";
import { navButton, TopicBody, topicName } from "./LearnSidecar";

/** The phone's Back gesture closes the modal: it opens on a history entry of its own (#849 item 11). */
export const HISTORY_KEY = "learnModal";

/**
 * The modal's history entry, owned here alone (#850 review item 1). Opening pushes one entry,
 * marked only with this key (the router's own state isn't copied). Closing, however it happens,
 * unmounts the modal, and unmounting pops that entry if it is still the current one. The pop
 * waits one task, so a remount in the same commit (React's development double mount) keeps the
 * entry instead of popping and pushing it again.
 */
let pendingPop: number | null = null;

function ownEntry(): string {
  if (pendingPop !== null) {
    window.clearTimeout(pendingPop);
    pendingPop = null;
    const kept = (window.history.state ?? {})[HISTORY_KEY];
    if (typeof kept === "string") return kept;
  }
  const token = `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  window.history.pushState({ [HISTORY_KEY]: token }, "");
  return token;
}

function releaseEntry(token: string) {
  pendingPop = window.setTimeout(() => {
    pendingPop = null;
    // By now the modal is gone, so the pop this takes closes nothing.
    if ((window.history.state ?? {})[HISTORY_KEY] === token) window.history.back();
  }, 0);
}

/** Makes everything on the body but `keep` inert, and gives back what was there before. */
function inertExcept(keep: Element): () => void {
  const changed: Element[] = [];
  for (const node of Array.from(document.body.children)) {
    if (node === keep || node.hasAttribute("inert")) continue;
    node.setAttribute("inert", "");
    changed.push(node);
  }
  return () => changed.forEach((node) => node.removeAttribute("inert"));
}

/**
 * Stops the page behind from scrolling, keeping where it is. iOS Safari scrolls the body through
 * `overflow: hidden`, so the body is pinned with `position: fixed` at its scroll offset and put
 * back there on release (#850 review item 4); the page's own scroll containers get
 * `overflow: hidden`.
 */
function lockScroll(): () => void {
  const body = document.body;
  const scrollY = window.scrollY;
  const bodyBefore = { position: body.style.position, top: body.style.top, width: body.style.width, overflow: body.style.overflow };
  body.style.position = "fixed";
  body.style.top = `-${scrollY}px`;
  body.style.width = "100%";
  body.style.overflow = "hidden";
  const roots = Array.from(document.querySelectorAll<HTMLElement>("[data-workbench-scroll-root]"));
  const before = roots.map((el) => el.style.overflow);
  roots.forEach((el) => (el.style.overflow = "hidden"));
  return () => {
    roots.forEach((el, i) => (el.style.overflow = before[i]!));
    Object.assign(body.style, bodyBefore);
    if (window.scrollY !== scrollY) window.scrollTo(0, scrollY);
  };
}

/** The modal's ←/→: 44×44 touch targets like × (#849 review); its own class, so no height competes. */
const arrowButton =
  "inline-flex h-11 w-11 items-center justify-center rounded border border-line bg-surface text-[12px] text-ink hover:bg-surface-sunk disabled:cursor-not-allowed disabled:opacity-40 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";

const FOCUSABLE = 'button, a[href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

/** The element itself when it can take focus, else a control inside it (#850 review item 6). */
function focusTarget(el: HTMLElement): HTMLElement {
  if (el.matches(FOCUSABLE) || el.tabIndex >= 0) return el;
  return el.querySelector<HTMLElement>(FOCUSABLE) ?? el;
}

/**
 * Learn's help below 900px (#849): one topic's served text in a dialog over the page. A bottom
 * sheet up to 639px, a centred dialog from 640px; during a tour a lower sheet, so the outlined
 * target shows above it. ×, the backdrop, Escape and Back close it; the page keeps its scroll,
 * focus goes back to what was tapped, and Learn mode stays as it was.
 */
export function LearnModal() {
  const learn = useLearn();
  const titleId = useId();
  const titleRef = useRef<HTMLHeadingElement>(null);
  const portal = useRef<HTMLDivElement | null>(null);
  if (!portal.current && typeof document !== "undefined") {
    portal.current = document.createElement("div");
    portal.current.setAttribute("data-learn-modal-root", "");
  }
  const learnRef = useRef(learn);
  learnRef.current = learn;

  useEffect(() => {
    const root = portal.current!;
    document.body.appendChild(root);
    const restoreInert = inertExcept(root);
    const unlock = lockScroll();
    const token = ownEntry();
    // Back leaves the modal's entry: it closes the modal only, and the page stays.
    const onPop = (event: PopStateEvent) => {
      if ((event.state ?? {})[HISTORY_KEY] === token) return;
      learnRef.current?.closeModal();
    };
    // Escape closes the modal wherever focus is, the body included, before the page sees it
    // (#850 review item 2); a second Escape, back on the page, turns Learn off.
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopImmediatePropagation();
      learnRef.current?.closeModal();
    };
    window.addEventListener("popstate", onPop);
    document.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("popstate", onPop);
      document.removeEventListener("keydown", onKey, true);
      unlock();
      restoreInert();
      root.remove();
      releaseEntry(token);
      // Only now, with the page no longer inert, can focus go back to what was tapped.
      const back = learnRef.current?.takeRestoreFocus();
      if (back?.isConnected) focusTarget(back).focus({ preventScroll: true });
    };
  }, []);

  const focusRequest = learn?.focusRequest ?? 0;
  const entryTopic = learn?.entry?.topic;
  useEffect(() => {
    titleRef.current?.focus({ preventScroll: true });
  }, [focusRequest, entryTopic]);

  if (!learn || !portal.current) return null;
  const { entry, activeTour } = learn;
  const topic = entry ? learn.topic(entry.topic) : undefined;

  const close = learn.closeModal;

  return createPortal(
    <div className="fixed inset-0 z-50" data-testid="learn-modal-layer">
      <div
        aria-hidden="true"
        data-testid="learn-modal-backdrop"
        // During a tour the page stays visible behind; taps on it still only close the modal.
        className={cn("absolute inset-0", activeTour ? "bg-transparent" : "bg-black/40")}
        onClick={close}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        data-testid="learn-modal"
        className={cn(
          "absolute flex flex-col overflow-hidden border border-line bg-surface-raised text-[13px] leading-snug text-ink shadow-2xl",
          "inset-x-0 bottom-0 rounded-t-xl pb-[env(safe-area-inset-bottom)]",
          activeTour
            ? "max-h-[50dvh]"
            : "max-h-[85dvh] sm:inset-x-auto sm:bottom-auto sm:left-1/2 sm:top-1/2 sm:max-h-[80dvh] sm:w-[min(480px,calc(100vw-2rem))] sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-xl sm:pb-0",
        )}
      >
        <div className="flex items-center gap-1.5 border-b border-line px-3 py-1.5">
          {activeTour ? (
            <p className="text-[12px] font-semibold" aria-live="polite">
              Step {activeTour.step + 1} of {activeTour.tour.steps.length}
            </p>
          ) : (
            <>
              <button type="button" className={arrowButton} onClick={learn.back} disabled={!learn.canBack} aria-label="Back to the previous explanation">
                ←
              </button>
              <button type="button" className={arrowButton} onClick={learn.forward} disabled={!learn.canForward} aria-label="Forward to the next explanation">
                →
              </button>
            </>
          )}
          <span className="flex-1" />
          <button
            type="button"
            aria-label={activeTour ? "Pause the tour" : "Close"}
            title={activeTour ? "Pause the tour" : "Close"}
            className="inline-flex h-11 w-11 items-center justify-center rounded text-[16px] text-ink hover:bg-surface-sunk focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
            onClick={close}
          >
            ✕
          </button>
        </div>
        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain px-3 py-3">
          <h2 id={titleId} ref={titleRef} tabIndex={-1} className="text-[15px] focus:outline-none font-semibold text-heading" aria-live="polite">
            {entry ? (topic?.title ?? topicName(entry.topic)) : "Tour"}
          </h2>
          {entry ? <TopicBody entry={entry} /> : null}
        </div>
        {activeTour ? (
          <nav aria-label="Tour" className="flex flex-wrap gap-1.5 border-t border-line bg-accent-soft px-3 py-2" data-testid="learn-tour">
            <button type="button" className={navButton} onClick={learn.prevStep} disabled={activeTour.step === 0}>
              Back
            </button>
            <button
              type="button"
              className="inline-flex h-8 items-center rounded border px-3 text-[12px] font-semibold text-white hover:opacity-90 focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-1"
              style={{ background: "rgb(47 91 211)", borderColor: "rgb(47 91 211)" }}
              onClick={learn.nextStep}
            >
              {activeTour.step + 1 < activeTour.tour.steps.length ? "Next" : "Finish"}
            </button>
            <button type="button" className={navButton} onClick={learn.skipTour}>
              Skip tour
            </button>
          </nav>
        ) : null}
      </div>
    </div>,
    portal.current,
  );
}
