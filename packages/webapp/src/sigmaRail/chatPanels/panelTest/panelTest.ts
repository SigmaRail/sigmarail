/**
 * The panel test (ADR 0144 rule 7): it draws, one button calls a named read tool and one a named
 * write tool, and each answer or refusal is shown in full. Nothing is called on opening.
 */
import type { ToolAnswer } from "../strategyChange/panelHost";
import { THROWAWAY_STRATEGY, WORDS } from "./words";

export const READ_TOOL = "GetSigmaRailReadiness";
export const WRITE_TOOL = "EditSigmaRailStrategy";

export type PanelTestHost = {
  /** Resolves with what the chat app says of itself once connected. */
  connect(): Promise<{ buttons: string; shownAs: string }>;
  callTool(name: string, args: Record<string, unknown>): Promise<ToolAnswer>;
  /** The tenant the assistant opened the panel for, when it named one. */
  tenantContext(): string | undefined;
};

const reason = (error: unknown) => (error instanceof Error ? error.message : String(error));

function element<K extends keyof HTMLElementTagNameMap>(parent: HTMLElement, tag: K, text = "") {
  const made = document.createElement(tag);
  made.textContent = text;
  parent.appendChild(made);
  return made;
}

export function writeArguments(tenantContext: string | undefined): Record<string, unknown> {
  return {
    ...(tenantContext ? { tenantContext } : {}),
    irId: THROWAWAY_STRATEGY,
    expectedHash: "0".repeat(64),
    operations: [{ op: "set_name", name: "Panel test" }],
  };
}

export function drawPanelTest(root: HTMLElement, host: PanelTestHost): void {
  element(root, "h1", WORDS.title);
  element(root, "p", WORDS.intro);
  const connection = element(root, "p", WORDS.connecting);
  connection.setAttribute("role", "status");

  const button = (label: string, hint: string, name: string, args: () => Record<string, unknown>) => {
    const section = element(root, "section");
    const pressed = element(section, "button", label);
    pressed.type = "button";
    element(section, "p", hint);
    const state = element(section, "p");
    state.setAttribute("role", "status");
    const answer = element(section, "pre");
    pressed.addEventListener("click", async () => {
      pressed.disabled = true;
      state.textContent = WORDS.waiting;
      answer.textContent = "";
      try {
        const got = await host.callTool(name, args());
        state.textContent = got.kind === "answer" ? WORDS.answered : WORDS.refused;
        answer.textContent = got.kind === "answer" ? JSON.stringify(got.value, null, 2) : got.message;
      } catch (error) {
        state.textContent = WORDS.noAnswer(reason(error));
      }
      pressed.disabled = false;
    });
  };
  const tenant = () => host.tenantContext();
  button(WORDS.read, WORDS.readHint, READ_TOOL, () => (tenant() ? { tenantContext: tenant() } : {}));
  button(WORDS.write, WORDS.writeHint, WRITE_TOOL, () => writeArguments(tenant()));

  host.connect().then(
    ({ buttons, shownAs }) => (connection.textContent = WORDS.connected(buttons, shownAs)),
    (error) => (connection.textContent = WORDS.notConnected(reason(error))),
  );
}
