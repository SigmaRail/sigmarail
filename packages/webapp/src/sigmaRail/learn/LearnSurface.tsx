import { useEffect, useRef, type ReactNode } from "react";
import { cn } from "../lib/utils";
import { LearnSidecar } from "./LearnSidecar";
import { useLearn } from "./LearnProvider";

/** Hover outline (innermost target only), the tour's spotlight, and a visible focus ring. */
const LEARN_CSS = `
[data-learn-surface="on"] [data-learn]{cursor:help}
[data-learn-surface="on"] [data-learn]:hover:not(:has([data-learn]:hover)){outline:2px dashed rgb(47 91 211 / .7);outline-offset:2px;border-radius:4px}
[data-learn-surface="on"] [data-learn]:focus-visible{outline:2px solid rgb(47 91 211);outline-offset:2px}
[data-learn-spot]{outline:3px solid rgb(47 91 211) !important;outline-offset:3px;border-radius:6px;box-shadow:0 0 0 6px rgb(47 91 211 / .15);transition:outline-color .2s}
`;

const NATIVE = new Set(["A", "BUTTON", "INPUT", "SELECT", "TEXTAREA", "SUMMARY"]);
const SPOT_WAIT_MS = 4000;

function findTarget(root: HTMLElement, target: string): HTMLElement | null {
  const esc = typeof CSS !== "undefined" && CSS.escape ? CSS.escape(target) : target.replace(/"/g, '\\"');
  return (
    root.querySelector<HTMLElement>(`[data-learn-id="${esc}"]`) ??
    root.querySelector<HTMLElement>(`[data-learn="${esc}"]`)
  );
}

/**
 * The page with Learn mode around it (#684): the real UI on the left and, when a topic is open
 * or a tour runs, the explanation sidecar on the right. The sidecar pushes the content aside;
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
  const mainRef = useRef<HTMLDivElement>(null);
  const enabled = Boolean(learn?.enabled);
  const open = learn?.open;
  const setValue = learn?.setValue;
  const step = learn?.activeStep ?? null;

  useEffect(() => {
    const main = mainRef.current;
    if (!main || !enabled || !open) return;
    const targetOf = (node: EventTarget | null) =>
      node instanceof Element ? (node.closest("[data-learn]") as HTMLElement | null) : null;
    const show = (el: HTMLElement) => open(el.dataset.learn!, el.dataset.learnValue);
    // Capture, so the explanation opens even when a control stops the click; the control still
    // does what it does.
    const onClick = (event: MouseEvent) => {
      const el = targetOf(event.target);
      if (el && main.contains(el)) show(el);
    };
    const onKey = (event: KeyboardEvent) => {
      const el = targetOf(event.target);
      if (!el || !main.contains(el)) return;
      if (event.key === "F1") {
        event.preventDefault();
        show(el);
      } else if ((event.key === "Enter" || event.key === " ") && event.target === el && !NATIVE.has(el.tagName)) {
        event.preventDefault();
        show(el);
      }
    };
    main.addEventListener("click", onClick, true);
    main.addEventListener("keydown", onKey, true);
    return () => {
      main.removeEventListener("click", onClick, true);
      main.removeEventListener("keydown", onKey, true);
    };
  }, [enabled, open]);

  // The tour's spotlight: outline the step's target and scroll to it, waiting for a new route
  // to render it.
  useEffect(() => {
    const main = mainRef.current;
    if (!main || !step) return;
    let spot: HTMLElement | null = null;
    const place = () => {
      const el = findTarget(main, step.target);
      if (!el) return false;
      spot = el;
      el.setAttribute("data-learn-spot", "");
      el.scrollIntoView?.({ block: "center", behavior: "smooth" });
      // The spotlighted control's value in this strategy, whichever topic the step opens.
      setValue?.(el.dataset.learnValue);
      return true;
    };
    let observer: MutationObserver | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    if (!place()) {
      observer = new MutationObserver(() => {
        if (place()) {
          observer?.disconnect();
          observer = null;
        }
      });
      observer.observe(main, { childList: true, subtree: true });
      timer = setTimeout(() => observer?.disconnect(), SPOT_WAIT_MS);
    }
    return () => {
      observer?.disconnect();
      if (timer) clearTimeout(timer);
      (spot as HTMLElement | null)?.removeAttribute("data-learn-spot");
    };
  }, [step, setValue]);

  const sidecarOpen = Boolean(learn && (learn.entry || learn.activeTour));
  return (
    <div className={cn("flex min-h-0 w-full flex-1", className)}>
      <style>{LEARN_CSS}</style>
      <div
        ref={mainRef}
        data-learn-surface={enabled ? "on" : "off"}
        data-testid="learn-main"
        className={mainClassName}
      >
        {children}
      </div>
      {sidecarOpen ? <LearnSidecar /> : null}
    </div>
  );
}
