import { useRef } from "react";

/**
 * Where focus can go when the control that opened something is gone (#1402): "page" is the page's
 * heading (the strategy's name in the editor), the others are controls a page may show again.
 */
export type FocusHome = "page" | "choose-screen" | `read:${string}` | `copy:${string}`;

/** Marks an element as a place focus can return to. */
export const focusHome = (name: FocusHome) => ({ "data-focus-home": name });

/** Focus the named control on the page now shown or, without it, the page's heading. */
export function focusPage(control?: FocusHome, options?: FocusOptions) {
  const homes = [...document.querySelectorAll<HTMLElement>("[data-focus-home]")];
  const named = (name?: FocusHome) => homes.find((home) => home.dataset.focusHome === name);
  (named(control) ?? named("page"))?.focus(options);
}

/** Whether focus has fallen to the document's body: no control has it. */
export const focusIsLost = () => !document.activeElement || document.activeElement === document.body;

const CONTROL = "a[href], button, input, select, textarea, summary, [role=button], [tabindex]";

/**
 * The control last clicked, tapped or keyed. Safari doesn't focus a button on a click or tap, so
 * the focused element can't say what opened a dialog.
 */
let lastUsed: Element | null = null;
document.addEventListener("click", (event) => (lastUsed = (event.target as Element).closest(CONTROL)), true);
document.addEventListener("keydown", () => (lastUsed = focusIsLost() ? null : document.activeElement), true);

/**
 * Props for a dialog's content that give focus back when it closes. Radix returns focus only to
 * its own trigger, and these dialogs are opened by other buttons. It goes to the control that opened
 * the dialog; if that is gone, to `control` on the page now shown, or that page's heading, without
 * scrolling there.
 */
export function useFocusReturn(control?: FocusHome) {
  const openedFrom = useRef<HTMLElement | null>(null);
  // As it was on opening: by the time the dialog closes, its props may already be cleared.
  const homeControl = useRef(control);
  return {
    onOpenAutoFocus: () => {
      openedFrom.current = (lastUsed?.isConnected ? lastUsed : document.activeElement) as HTMLElement | null;
      homeControl.current = control;
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      const from = openedFrom.current;
      if (from?.isConnected && from !== document.body) from.focus();
      else if (focusIsLost()) focusPage(homeControl.current, { preventScroll: true });
    },
  };
}
