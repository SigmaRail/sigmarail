import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "../lib/utils";
import { LearnBar } from "./LearnBar";
import { LearnModal } from "./LearnModal";
import { LearnSidecar } from "./LearnSidecar";
import { useLearn } from "./LearnProvider";

/** Hover outline (innermost target only), the tour's spotlight, and a visible focus ring. */
const LEARN_CSS = `
[data-learn-surface="on"] [data-learn]{cursor:help}
[data-learn-surface="on"] [data-learn]:hover:not(:has([data-learn]:hover)){outline:2px solid rgb(47 91 211);outline-offset:2px;border-radius:4px;background-color:rgb(47 91 211 / .06)}
[data-learn-surface="on"] [data-learn]:focus-visible{outline:2px solid rgb(47 91 211);outline-offset:2px}
[data-learn-spot]{scroll-margin-top:3.5rem;outline:3px solid rgb(47 91 211) !important;outline-offset:3px;border-radius:6px;box-shadow:0 0 0 6px rgb(47 91 211 / .15);transition:outline-color .2s}
[data-learn-surface="on"] tr[data-learn]:hover:not(:has([data-learn]:hover))>td{background:rgb(47 91 211 / .08)}
tr[data-learn-spot]{outline:none !important;box-shadow:none}
tr[data-learn-spot]>td{background:rgb(47 91 211 / .12);box-shadow:inset 0 3px 0 rgb(47 91 211),inset 0 -3px 0 rgb(47 91 211)}
tr[data-learn-spot]>td:first-child{box-shadow:inset 3px 3px 0 rgb(47 91 211),inset 0 -3px 0 rgb(47 91 211)}
tr[data-learn-spot]>td:last-child{box-shadow:inset -3px 3px 0 rgb(47 91 211),inset 0 -3px 0 rgb(47 91 211)}
`;

/** Where the hover label sits: above the hovered target, or below it near the top edge. */
type HoverLabel = { top: number; left: number; title: string };

/** How far the paused hint stays from its control, and from the window's edges and the Learn panel. */
const HELD_GAP = 6;
const HELD_MARGIN = 8;

/** Below the control where the whole hint fits, else above it, else inside the window (#1402). */
function placeHeld(control: DOMRect, hint: DOMRect, right: number): { top: number; left: number } {
  const lowest = window.innerHeight - HELD_MARGIN - hint.height;
  const below = Math.max(HELD_MARGIN, control.bottom + HELD_GAP);
  const above = control.top - HELD_GAP - hint.height;
  return {
    top: below <= lowest ? below : above >= HELD_MARGIN ? above : Math.max(HELD_MARGIN, Math.min(below, lowest)),
    left: Math.max(HELD_MARGIN, Math.min(control.left, right - HELD_MARGIN - hint.width)),
  };
}

const NATIVE = new Set(["A", "BUTTON", "INPUT", "SELECT", "TEXTAREA", "SUMMARY"]);

function findTarget(root: HTMLElement, target: string): HTMLElement | null {
  const esc = typeof CSS !== "undefined" && CSS.escape ? CSS.escape(target) : target.replace(/"/g, '\\"');
  return (
    root.querySelector<HTMLElement>(`[data-learn-id="${esc}"]`) ??
    root.querySelector<HTMLElement>(`[data-learn="${esc}"]`)
  );
}

/** Controls that act when clicked; in Learn mode they only read. */
const ACTS = 'button, input, select, textarea, [role="button"], [role="menuitem"], [role="checkbox"], [role="radio"], [role="switch"]';

/**
 * The page with Learn mode around it (#684): the real UI on the left and, while Learn is on,
 * the explanation sidecar on the right. The sidecar pushes the content aside;
 * it never covers it. Outside Learn mode this renders the content and nothing else.
 */
export function LearnSurface({
  children,
  className,
  mainClassName = "flex min-h-0 min-w-0 flex-1 flex-col",
}: {
  children: ReactNode;
  className?: string;
  /** Layout of the content column; by default a flex column, like the page it wraps. */
  mainClassName?: string;
}) {
  const learn = useLearn();
  // The latest Learn state, for listeners that outlive a render (a tour can start after they're added).
  const learnRef = useRef(learn);
  learnRef.current = learn;
  const mainRef = useRef<HTMLDivElement>(null);
  const narrowRef = useRef(false);
  narrowRef.current = Boolean(learn?.narrow);
  const enabled = Boolean(learn?.enabled);
  const narrow = Boolean(learn?.narrow);
  const explain = learn?.explain;
  // A control Learn mode held back, so the page says why instead of silently doing nothing.
  const [held, setHeld] = useState<{ label: string; control: DOMRect } | null>(null);
  const heldRef = useRef<HTMLDivElement>(null);
  const [heldAt, setHeldAt] = useState({ top: HELD_MARGIN, left: HELD_MARGIN });
  useEffect(() => {
    if (!held) return;
    const timer = window.setTimeout(() => setHeld(null), 4000);
    return () => window.clearTimeout(timer);
  }, [held]);
  useEffect(() => {
    if (!enabled) setHeld(null);
  }, [enabled]);
  // Placed by its real size, before it is painted. The page's right edge is where the Learn panel starts.
  useLayoutEffect(() => {
    if (!held || !heldRef.current || !mainRef.current) return;
    const right = Math.min(window.innerWidth, mainRef.current.getBoundingClientRect().right);
    setHeldAt(placeHeld(held.control, heldRef.current.getBoundingClientRect(), right));
  }, [held, narrow]);
  const open = learn?.open;
  const setValue = learn?.setValue;
  const step = learn?.activeStep ?? null;
  const topicOf = learn?.topic;
  const [hover, setHover] = useState<HoverLabel | null>(null);

  // In Learn mode every target says so on hover: an outline (CSS above) and a short label.
  useEffect(() => {
    const main = mainRef.current;
    // Below 900px there is no hover label: phones have no hover (#849 item 5).
    if (!main || !enabled || narrow) {
      setHover(null);
      return;
    }
    const onOver = (event: MouseEvent) => {
      const el = event.target instanceof Element ? (event.target.closest("[data-learn]") as HTMLElement | null) : null;
      if (!el || !main.contains(el)) {
        setHover(null);
        return;
      }
      const rect = el.getBoundingClientRect();
      const title = topicOf?.(el.dataset.learn!)?.title;
      setHover({
        top: rect.top >= 28 ? rect.top - 26 : rect.bottom + 6,
        left: Math.max(4, rect.left),
        title: title ? `Click to explain: ${title}` : "Click to explain",
      });
    };
    const clear = () => setHover(null);
    main.addEventListener("mouseover", onOver);
    main.addEventListener("mouseleave", clear);
    window.addEventListener("scroll", clear, true);
    return () => {
      main.removeEventListener("mouseover", onOver);
      main.removeEventListener("mouseleave", clear);
      window.removeEventListener("scroll", clear, true);
    };
  }, [enabled, narrow, topicOf]);

  useEffect(() => {
    const main = mainRef.current;
    if (!main || !enabled || !open) return;
    const targetOf = (node: EventTarget | null) =>
      node instanceof Element ? (node.closest("[data-learn]") as HTMLElement | null) : null;
    // Below 900px the topic opens in the help modal; on close, focus goes back to what was
    // tapped: the control itself, or the target when it can take focus.
    const show = (el: HTMLElement, node?: Element | null) => {
      if (!narrow || !explain) {
        open(el.dataset.learn!, el.dataset.learnValue);
        return;
      }
      const control = node?.closest<HTMLElement>(`${ACTS}, a[href], [tabindex]`);
      explain(el.dataset.learn!, el.dataset.learnValue, control && el.contains(control) ? control : el);
    };
    const hold = (control: Element | null) => {
      if (!control) return;
      const label = (control.getAttribute("aria-label") || control.textContent || "This control").trim().slice(0, 40);
      setHeld({ label, control: control.getBoundingClientRect() });
    };
    // In Learn mode a click on a target explains it and does nothing else, so reading never
    // edits or deletes. Navigation still works: tabs (which switch on mouse down) and controls
    // marked `data-learn-pass`, such as Open.
    const passes = (node: Element | null) => Boolean(node?.closest('[role="tab"], [data-learn-pass], a[href]'));
    const onClick = (event: MouseEvent) => {
      const node = event.target instanceof Element ? event.target : null;
      const el = targetOf(event.target);
      if (el && main.contains(el)) show(el, node);
      if (passes(node)) return;
      // Any other control does nothing while Learn is on, target or not: Save, Run backtest and
      // menus included (#712), as the sidecar says.
      if (el || node?.closest(ACTS)) {
        event.preventDefault();
        event.stopPropagation();
        // A target explains itself in the sidecar; any other control says why it did nothing.
        if (!el) hold(node!.closest(ACTS));
      }
    };
    // Menus open on pointer down or a key, before any click (#712).
    const onPointerDown = (event: PointerEvent) => {
      const node = event.target instanceof Element ? event.target : null;
      if (node?.closest("[aria-haspopup]") && !passes(node)) {
        event.preventDefault();
        event.stopPropagation();
        if (!targetOf(node)) hold(node.closest("[aria-haspopup]"));
      }
    };
    const onMenuKey = (event: KeyboardEvent) => {
      const node = event.target instanceof Element ? event.target : null;
      if (/^(Enter| |ArrowDown|ArrowUp)$/.test(event.key) && node?.closest("[aria-haspopup]") && !passes(node)) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    const onKey = (event: KeyboardEvent) => {
      // Escape anywhere on the page closes Learn, as it does in the sidecar (#687 review). Menus
      // and dialogs open outside the page, so their own Escape is left to them.
      if (event.key === "Escape" && !event.defaultPrevented) {
        event.preventDefault();
        const current = learnRef.current;
        if (current?.activeTour) current.skipTour();
        current?.turnOff();
        return;
      }
      const el = targetOf(event.target);
      if (!el || !main.contains(el)) return;
      const fromKeyboard = () => learn?.openFromKeyboard(el.dataset.learn!, el.dataset.learnValue, event.target as HTMLElement);
      if (event.key === "F1") {
        event.preventDefault();
        fromKeyboard();
      } else if ((event.key === "Enter" || event.key === " ") && event.target === el && !NATIVE.has(el.tagName)) {
        event.preventDefault();
        fromKeyboard();
      }
    };
    // Reading never edits: typing into a field, and arrow keys on a select, do nothing.
    const onBeforeInput = (event: Event) => event.preventDefault();
    const onSelectKey = (event: KeyboardEvent) => {
      const stepper = event.target instanceof HTMLSelectElement || (event.target instanceof HTMLInputElement && event.target.type === "number");
      if (stepper && /^(Arrow|Home|End|Page)/.test(event.key)) event.preventDefault();
    };
    // Right after a page load nothing has focus, so a key lands on the body, outside the page.
    const onBodyKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      // While the help modal is open, Escape is its own: it closes the modal, not Learn (#850).
      if (learnRef.current?.modalOpen) return;
      if (event.target !== document.body && event.target !== document.documentElement) return;
      onKey(event);
    };
    document.addEventListener("keydown", onBodyKey);
    main.addEventListener("click", onClick, true);
    main.addEventListener("pointerdown", onPointerDown, true);
    main.addEventListener("keydown", onMenuKey, true);
    main.addEventListener("keydown", onKey, true);
    main.addEventListener("keydown", onSelectKey, true);
    main.addEventListener("beforeinput", onBeforeInput, true);
    return () => {
      document.removeEventListener("keydown", onBodyKey);
      main.removeEventListener("click", onClick, true);
      main.removeEventListener("pointerdown", onPointerDown, true);
      main.removeEventListener("keydown", onMenuKey, true);
      main.removeEventListener("keydown", onKey, true);
      main.removeEventListener("keydown", onSelectKey, true);
      main.removeEventListener("beforeinput", onBeforeInput, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, narrow, open, explain, learn?.openFromKeyboard]);

  // The tour's spotlight: outline the step's target and scroll to it. It keeps watching for the
  // whole step, so a target that renders late (a slow report) or is rendered again still gets it.
  useEffect(() => {
    const main = mainRef.current;
    if (!main || !step) return;
    let spot: HTMLElement | null = null;
    const place = () => {
      if (spot?.isConnected && spot.hasAttribute("data-learn-spot")) return;
      const el = findTarget(main, step.target);
      if (!el) return;
      const moved = el !== spot;
      spot = el;
      el.setAttribute("data-learn-spot", "");
      if (moved) {
        // Below 900px the tour's sheet covers the lower half, so the target goes to the top.
        el.scrollIntoView?.({ block: narrowRef.current ? "start" : "center", behavior: "smooth" });
        // The spotlighted control's value in this strategy, whichever topic the step opens.
        setValue?.(el.dataset.learnValue);
      }
    };
    place();
    const observer = new MutationObserver(place);
    observer.observe(main, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      (spot as HTMLElement | null)?.removeAttribute("data-learn-spot");
    };
  }, [step, setValue]);

  // The sidecar is Learn mode: open while Learn is on, closed by its ✕.
  const sidecarOpen = enabled;
  return (
    <div className={cn("flex min-h-0 w-full flex-1", className)}>
      <style>{LEARN_CSS}</style>
      <div
        ref={mainRef}
        data-learn-surface={enabled ? "on" : "off"}
        data-testid="learn-main"
        // The Learn bar covers no page control: the page gets its height as bottom padding.
        className={cn(mainClassName, narrow && enabled && "pb-[calc(4.5rem+env(safe-area-inset-bottom))]")}
      >
        {children}
      </div>
      {hover ? (
        <div
          aria-hidden="true"
          data-testid="learn-hover-label"
          className="pointer-events-none fixed z-50 max-w-xs truncate rounded px-1.5 py-0.5 text-xs font-medium text-white shadow"
          style={{ top: hover.top, left: hover.left, background: "rgb(47 91 211)" }}
        >
          {hover.title}
        </div>
      ) : null}
      {held && !narrow ? (
        <div
          ref={heldRef}
          role="status"
          data-testid="learn-held"
          // As wide as its text up to 20rem wherever it sits, so its measured size holds where it is put.
          className="fixed z-50 w-max max-w-xs [overflow-wrap:anywhere] rounded border border-line bg-surface-raised px-2 py-1 text-[12px] text-ink shadow-lg"
          style={heldAt}
        >
          Learn is on, so “{held.label}” is paused. Close Learn (✕ or Esc) to use it.
        </div>
      ) : null}
      {sidecarOpen && !narrow ? <LearnSidecar /> : null}
      {enabled && narrow ? <LearnBar held={held?.label ?? null} /> : null}
      {learn?.modalOpen ? <LearnModal /> : null}
    </div>
  );
}
