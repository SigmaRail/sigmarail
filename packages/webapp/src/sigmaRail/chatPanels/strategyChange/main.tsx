/** The strategy change panel's page: connects the panel to the chat app that shows it. */
import { App } from "@modelcontextprotocol/ext-apps/app-with-deps";
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";

import { chatPanelHost, requestFromToolInput } from "./chatHost";
import { CHAT_WORDS } from "./chatWords";
import { StrategyChangePanel } from "./StrategyChangePanel";
import type { PanelRequest } from "./panelModel";

type Shown =
  | { kind: "connecting" }
  | { kind: "waiting" }
  | { kind: "notConnected"; reason: string }
  | { kind: "noProposal" }
  | { kind: "open"; request: PanelRequest; opened: number };

const app = new App({ name: "SigmaRail strategy changes", version: "1" });
const host = chatPanelHost(app);

const dark = (theme: unknown) => document.documentElement.classList.toggle("dark", theme === "dark");

function Page() {
  const [shown, setShown] = useState<Shown>({ kind: "connecting" });
  useEffect(() => {
    let opened = 0;
    // The proposal is the trial tool's own arguments; the panel tries them itself once it has them.
    app.ontoolinput = (input) => {
      const request = requestFromToolInput(input.arguments);
      setShown(request ? { kind: "open", request, opened: ++opened } : { kind: "noProposal" });
    };
    app.onhostcontextchanged = (context) => {
      if (context.theme) dark(context.theme);
    };
    app.connect().then(
      () => {
        dark(app.getHostContext()?.theme);
        setShown((now) => (now.kind === "connecting" ? { kind: "waiting" } : now));
      },
      (error: unknown) => setShown({ kind: "notConnected", reason: error instanceof Error ? error.message : String(error) }),
    );
  }, []);

  if (shown.kind === "open") return <StrategyChangePanel key={shown.opened} request={shown.request} host={host} />;
  const sentence =
    shown.kind === "connecting" ? CHAT_WORDS.connecting
    : shown.kind === "waiting" ? CHAT_WORDS.waiting
    : shown.kind === "noProposal" ? CHAT_WORDS.noProposal
    : CHAT_WORDS.notConnected(shown.reason);
  return (
    <p className="p-3 text-sm text-ink" role="status">
      {sentence}
    </p>
  );
}

createRoot(document.getElementById("root")!).render(<Page />);
