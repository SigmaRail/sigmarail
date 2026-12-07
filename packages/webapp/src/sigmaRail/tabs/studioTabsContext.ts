import { createContext, useContext } from "react";

export type OpenStudioTab = (path: string, options?: { activate?: boolean }) => void;

/**
 * Present only in the installed app (display-mode: standalone), where Studio draws its own
 * tabs (issue #475). In a regular browser it is null and links open browser tabs as usual.
 */
export const StudioTabsContext = createContext<{ openTab: OpenStudioTab } | null>(null);

export function useStudioTabs(): { openTab: OpenStudioTab } | null {
  return useContext(StudioTabsContext);
}
