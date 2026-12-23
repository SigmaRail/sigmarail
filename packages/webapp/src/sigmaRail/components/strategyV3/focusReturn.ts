import { useRef } from "react";

/**
 * Props for a dialog's content that give focus back, when it closes, to the button that opened
 * it. Radix returns focus only to its own trigger, and these dialogs are opened by other buttons.
 */
export function useFocusReturn() {
  const openedFrom = useRef<HTMLElement | null>(null);
  return {
    onOpenAutoFocus: () => {
      openedFrom.current = document.activeElement as HTMLElement | null;
    },
    onCloseAutoFocus: (event: Event) => {
      const from = openedFrom.current;
      if (!from?.isConnected || from === document.body) return;
      event.preventDefault();
      from.focus();
    },
  };
}
