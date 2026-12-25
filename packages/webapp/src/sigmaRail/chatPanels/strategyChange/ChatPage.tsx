/**
 * The strategy change panel's page inside a chat app: what it shows before a proposal arrives, and
 * the one proposal it then keeps (ADR 0144).
 */
import type { App } from "@modelcontextprotocol/ext-apps/app-with-deps";
import { useEffect, useMemo, useState } from "react";

import { chatPanelHost, requestFromToolInput, type ChatApp } from "./chatHost";
import { CHAT_WORDS } from "./chatWords";
import { StrategyChangePanel } from "./StrategyChangePanel";
import type { PanelRequest } from "./panelModel";

/** The part of the chat app's connection the page uses. */
export type ChatPageApp = ChatApp & Pick<App, "ontoolinput" | "onhostcontextchanged" | "connect" | "getHostContext">;

type Shown =
  | { kind: "connecting" }
  | { kind: "waiting" }
  | { kind: "notConnected"; reason: string }
  | { kind: "noProposal" }
  | { kind: "open"; request: PanelRequest };

const dark = (theme: unknown) => document.documentElement.classList.toggle("dark", theme === "dark");

export function ChatPage({ app }: { app: ChatPageApp }) {
  const host = useMemo(() => chatPanelHost(app), [app]);
  const [shown, setShown] = useState<Shown>({ kind: "connecting" });
  useEffect(() => {
    // Read outside the state, so an input that arrives before the next draw is still a later one.
    let open = false;
    // The proposal is the trial tool's own arguments; the panel tries them itself once it has them.
    app.ontoolinput = (input) => {
      // Once a proposal is shown the page keeps it: the panel may have sent a save, and a new
      // panel would say nothing was saved. The assistant is told the later one was not shown.
      if (open) return host.laterProposal();
      const request = requestFromToolInput(input.arguments);
      open = request !== null;
      setShown(request ? { kind: "open", request } : { kind: "noProposal" });
    };
    app.onhostcontextchanged = (context) => {
      if (context.theme) dark(context.theme);
    };
    app.connect().then(
      () => {
        dark(app.getHostContext()?.theme);
        setShown((now) => (now.kind === "connecting" ? { kind: "waiting" } : now));
      },
      (error: unknown) => {
        const reason = error instanceof Error ? error.message : String(error);
        // Only over "connecting": its sentence says nothing was tried, and an open panel may have.
        setShown((now) => (now.kind === "connecting" ? { kind: "notConnected", reason } : now));
      },
    );
  }, [app, host]);

  if (shown.kind === "open") return <StrategyChangePanel request={shown.request} host={host} />;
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
