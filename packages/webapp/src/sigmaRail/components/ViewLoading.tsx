import { SECTION_NAMES } from "../tabs/tabModel";
import type { WorkbenchTab } from "../types";
import { PanelState } from "./PanelState";

/**
 * Shown the moment a rail click changes the view (#418): the page's name at once, in the shared
 * loading form (#1000). Each view group has its own Suspense boundary in the app shell, so a new
 * boundary shows this at once rather than keeping the previous view on screen.
 */
export function ViewLoading({ tab }: { tab: WorkbenchTab }) {
  return (
    <div className="flex min-h-0 flex-1 flex-col bg-surface-raised">
      <PanelState status={{ kind: "loading", what: SECTION_NAMES[tab] }} testId="view-loading" />
    </div>
  );
}

/** Before any page is known, while the app's own code arrives: the app's name, in the shared form (#1000). */
export function StudioLoading() {
  return (
    <main className="flex min-h-screen bg-surface-raised">
      <PanelState status={{ kind: "loading", what: "SigmaRail Studio" }} testId="studio-loading" />
    </main>
  );
}
