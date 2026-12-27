/**
 * The panel test (ADR 0144 rule 7): it draws, one button calls a named read tool and one a named
 * write tool, and each answer or error is shown in full. A third button asks the chat app to post a
 * message into the chat. Nothing is called on opening.
 */
import type { ToolAnswer } from "../strategyChange/panelHost";
import { POSTED_MESSAGE, THROWAWAY_NAME, THROWAWAY_STRATEGY, WORDS } from "./words";

export const READ_TOOL = "GetSigmaRailReadiness";
export const WRITE_TOOL = "EditSigmaRailStrategy";

export type PanelTestHost = {
  /** Resolves with what the chat app says of itself once connected. */
  connect(): Promise<{
    buttonsMayCall: boolean;
    mayPost: boolean;
    display?: string | undefined;
    platform?: string | undefined;
  }>;
  callTool(name: string, args: Record<string, unknown>): Promise<ToolAnswer>;
  /** Asks the chat app to post a message as the person's; `isError` is the app's refusal. */
  postMessage(text: string): Promise<{ isError?: boolean | undefined }>;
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
    operations: [{ op: "set_name", name: THROWAWAY_NAME }],
  };
}

const isEmpty = (value: unknown) => value === undefined || (typeof value === "string" && value.trim() === "");

/** What came back, in full: text as it came, anything else as JSON. */
const shown = (value: unknown) => (isEmpty(value) ? "" : typeof value === "string" ? value : JSON.stringify(value, null, 2));

/**
 * The sentence for the save button's answer. Only SigmaRail's own refusal, a value with `ok: false`
 * and a code, shows that nothing was saved; an error that came back does not say whose it is.
 */
export function saveResult(got: ToolAnswer): string {
  if (got.kind === "error") return WORDS.save.error;
  if (isEmpty(got.value)) return WORDS.save.empty;
  const value = got.value as { ok?: unknown; code?: unknown } | null;
  if (typeof value !== "object" || value === null) return WORDS.save.unreadable;
  if (value.ok === true) return WORDS.save.saved;
  if (value.ok !== false || typeof value.code !== "string" || value.code === "") return WORDS.save.unreadable;
  return value.code === "not_found" ? WORDS.save.expected : WORDS.save.refusedOtherwise;
}

/** The sentence for the read button's answer. Only a readiness answer shows that SigmaRail was reached. */
export function readResult(got: ToolAnswer): string {
  if (got.kind === "error") return WORDS.readError;
  if (isEmpty(got.value)) return WORDS.readEmpty;
  const status = (got.value as { overall_status?: unknown } | null)?.overall_status;
  return typeof status === "string" ? WORDS.answered : WORDS.readUnreadable;
}

export function drawPanelTest(root: HTMLElement, host: PanelTestHost): void {
  element(root, "h1", WORDS.title);
  element(root, "p", WORDS.intro);
  const connection = element(root, "p", WORDS.connecting);
  connection.setAttribute("role", "status");

  /** One test: `run` resolves with the sentence for the result and what is shown in full below it. */
  const test = (
    section: HTMLElement,
    label: string,
    hint: string,
    waiting: string,
    run: () => Promise<[string, string]>,
    failed: (reason: string) => string,
  ) => {
    const pressed = element(section, "button", label);
    pressed.type = "button";
    element(section, "p", hint);
    const state = element(section, "p");
    state.setAttribute("role", "status");
    const answer = element(section, "pre");
    pressed.addEventListener("click", async () => {
      pressed.disabled = true;
      state.textContent = waiting;
      answer.textContent = "";
      try {
        [state.textContent, answer.textContent] = await run();
      } catch (error) {
        state.textContent = failed(reason(error));
      }
      pressed.disabled = false;
    });
  };
  const button = (
    label: string,
    hint: string,
    name: string,
    args: () => Record<string, unknown>,
    result: (got: ToolAnswer) => string,
  ) => {
    const run = async (): Promise<[string, string]> => {
      const got = await host.callTool(name, args());
      return [result(got), got.kind === "answer" ? shown(got.value) : got.message];
    };
    test(element(root, "section"), label, hint, WORDS.waiting, run, WORDS.noAnswer);
  };
  const tenant = () => host.tenantContext();
  button(WORDS.read, WORDS.readHint, READ_TOOL, () => (tenant() ? { tenantContext: tenant() } : {}), readResult);
  button(WORDS.write, WORDS.writeHint, WRITE_TOOL, () => writeArguments(tenant()), saveResult);

  const post = element(root, "section");
  element(post, "h2", WORDS.post.title);
  const support = element(post, "p");
  const postIt = async (): Promise<[string, string]> => {
    const got = await host.postMessage(POSTED_MESSAGE);
    return got.isError ? [WORDS.post.refused, shown(got)] : [WORDS.post.accepted, ""];
  };
  test(post, WORDS.post.button, WORDS.post.hint, WORDS.post.waiting, postIt, WORDS.post.failed);

  host.connect().then(
    ({ buttonsMayCall, mayPost, display, platform }) => {
      support.textContent = mayPost ? WORDS.post.supported : WORDS.post.supportNotSaid;
      connection.textContent = WORDS.connected(
        buttonsMayCall ? WORDS.mayCall.yes : WORDS.mayCall.notSaid,
        display || WORDS.notSaid,
        platform || WORDS.notSaid,
      );
    },
    (error) => {
      support.textContent = WORDS.post.supportUnknown;
      connection.textContent = WORDS.notConnected(reason(error));
    },
  );
}
