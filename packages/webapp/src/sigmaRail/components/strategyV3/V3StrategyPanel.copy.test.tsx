/** "Copy" on a library card names the copy before anything is saved (#1402). */
import { readFileSync } from "fs";
import { join } from "path";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { fetchBacktestRuns, fetchBacktestSpecDetail, fetchBacktestSpecHead, fetchBacktestSpecs, saveBacktestSpec } from "../../api/backtests";
import { ApiError } from "../../api/httpErrors";
import { fetchCatalogTemplates } from "../../api/strategy";
import { fetchV3Authoring, validateV3Document } from "../../api/strategyV3";
import { readDraft } from "./v3Draft";
import { V3StrategyPanel } from "./V3StrategyPanel";
import type { V3Document } from "./v3Document";

jest.mock("../../api/backtests", () => ({
  fetchBacktestSpecs: jest.fn(),
  fetchBacktestSpecDetail: jest.fn(),
  fetchBacktestSpecHead: jest.fn(),
  saveBacktestSpec: jest.fn(),
  fetchBacktestRuns: jest.fn(),
  fetchBacktestJob: jest.fn(),
  submitBacktest: jest.fn(),
}));
jest.mock("../../api/strategy", () => ({ fetchCatalogTemplates: jest.fn() }));
jest.mock("../../api/strategyV3", () => ({ fetchV3Authoring: jest.fn(), validateV3Document: jest.fn() }));
jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
jest.mock("./V3UniverseResults", () => ({ V3UniverseResults: () => <div data-testid="universe-results" /> }));

const SPEC = join(__dirname, "../../../../../sigmarail-spec");
const authoring = JSON.parse(readFileSync(join(SPEC, "tests/fixtures/editing/authoring.json"), "utf-8")) as unknown;
const leaders = JSON.parse(readFileSync(join(SPEC, "examples/v3/liquid-rs-leaders.json"), "utf-8")) as V3Document;
const OPEN = { ...leaders, name: "Leaders" };
const OTHER = { ...leaders, name: "Quiet pullbacks" };

const save = saveBacktestSpec as jest.Mock;

/** What the server keeps, by ID, and its answers (strategy_store.py `_check_hash`). */
let stored: Map<string, V3Document>;
const hashOf = (doc: V3Document) => `hash of ${doc.name}`;
const answer = (id: string) => {
  const spec = stored.get(id);
  if (!spec) throw new ApiError("No such strategy.", 404, null);
  return { ir_id: id, title: spec.name || id, schema_status: "v3", is_template: false, spec, ir_content_hash: hashOf(spec) };
};
const serverSave = async (body: { ir_id: string; spec: V3Document; expected_hash?: string }) => {
  const current = stored.get(body.ir_id);
  if (current && !body.expected_hash) {
    const detail = "Saving an existing strategy requires expected_hash, the content hash this save replaces.";
    throw new ApiError(detail, 409, { code: "hash_required", detail, current_hash: hashOf(current) });
  }
  if (current && body.expected_hash !== hashOf(current)) throw new ApiError("Changed.", 409, { code: "conflict" });
  stored.set(body.ir_id, body.spec);
  return answer(body.ir_id);
};
const names = () => [...stored.values()].map((doc) => doc.name);
const noAnswer = () => new ApiError("Couldn't reach the server. Check your connection.", 0, null);

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  stored = new Map([["strat-1", OPEN], ["strat-2", OTHER]]);
  (fetchBacktestSpecs as jest.Mock).mockImplementation(async () => [...stored.keys()].map(answer));
  (fetchBacktestSpecDetail as jest.Mock).mockImplementation(async (id: string) => answer(id));
  (fetchBacktestSpecHead as jest.Mock).mockImplementation(async (id: string) => answer(id));
  (fetchBacktestRuns as jest.Mock).mockResolvedValue([]);
  (fetchCatalogTemplates as jest.Mock).mockResolvedValue([]);
  (fetchV3Authoring as jest.Mock).mockResolvedValue(authoring);
  (validateV3Document as jest.Mock).mockResolvedValue({ valid: true, diagnostics: [] });
  save.mockReset().mockImplementation(serverSave);
});

function Editor() {
  const [id, setId] = useState<string | null>("strat-1");
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }));
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <button type="button" onClick={() => setId("strat-1")}>
          Go back to Leaders
        </button>
        <V3StrategyPanel routeStrategyIrId={id} onNavigateStrategy={(next) => setId(next)} />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const editorName = () => screen.findByRole("textbox", { name: "Name of this strategy" }) as Promise<HTMLInputElement>;
const naming = () => screen.getByRole("dialog", { name: "Name your copy" });
const nameField = () => within(naming()).getByRole("textbox", { name: "Strategy name" }) as HTMLInputElement;
const createCopy = () => within(naming()).getByRole("button", { name: "Create copy" });

/** Open the library and press Copy on a strategy's card. */
async function pressCopy(title = "Quiet pullbacks") {
  await userEvent.click(screen.getByRole("button", { name: "Strategy library" }));
  const card = await screen.findByRole("generic", { name: title });
  const copy = within(card).getByRole("button", { name: "Copy" });
  expect(copy).toHaveAttribute("title", "Name a copy and open it");
  await userEvent.click(copy);
  return copy;
}

async function rename(name: string) {
  await userEvent.clear(nameField());
  await userEvent.type(nameField(), name);
}

describe("Copy on a library card (#1402)", () => {
  it("asks for a name over the library, says what happens to the copy, and saves nothing yet", async () => {
    render(<Editor />);
    await editorName();
    await pressCopy();
    expect(naming()).toHaveAccessibleDescription(
      "The copy is saved as a new strategy and opens in the editor. The original doesn't change.",
    );
    expect(nameField().value).toBe("Copy of Quiet pullbacks");
    expect(screen.getByText("Quiet pullbacks")).toBeInTheDocument();
    expect(save).not.toHaveBeenCalled();
  });

  it.each(["Cancel", "Close", "Escape"])("%s goes back to the library, to that card's Copy, with nothing added", async (how) => {
    render(<Editor />);
    await editorName();
    const copy = await pressCopy();
    if (how === "Escape") await userEvent.keyboard("{Escape}");
    else await userEvent.click(within(naming()).getByRole("button", { name: how }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Name your copy" })).toBeNull());
    expect(screen.getByRole("dialog", { name: /^Strategies/ })).toBeInTheDocument();
    await waitFor(() => expect(copy).toHaveFocus());
    expect(names()).toEqual(["Leaders", "Quiet pullbacks"]);
  });

  it("refuses an empty name and saves nothing", async () => {
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.clear(nameField());
    await userEvent.click(createCopy());
    expect(within(naming()).getByRole("alert")).toHaveTextContent(/^Enter a name for the copy\.$/);
    expect(save).not.toHaveBeenCalled();
  });

  it("Create copy adds one strategy with the name typed, opens it, and leaves the original alone", async () => {
    render(<Editor />);
    await editorName();
    await pressCopy();
    await rename("My pullbacks");
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("My pullbacks"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "My pullbacks"]);
    expect(stored.get("strat-2")).toEqual(OTHER);
    expect([...stored.values()][2]).toEqual({ ...OTHER, name: "My pullbacks" });
  });

  it("focus goes to the opened copy's name", async () => {
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("Copy of Quiet pullbacks"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(async () => expect(await editorName()).toHaveFocus());
  });

  it("focus goes to the copy's name when the copy takes a while to open", async () => {
    render(<Editor />);
    await editorName();
    await pressCopy();
    let open = () => undefined as void;
    (fetchBacktestSpecDetail as jest.Mock).mockImplementation(async (id: string) => {
      if (id !== "strat-2") await new Promise<void>((resolve) => (open = resolve));
      return answer(id);
    });
    await userEvent.click(createCopy());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(screen.queryByRole("textbox", { name: "Name of this strategy" })).toBeNull();
    await act(async () => open());
    expect(await editorName()).toHaveFocus();
  });

  it("a strategy with no name starts the field empty, never with its ID", async () => {
    stored.set("strat-3", { ...OTHER, name: "" });
    render(<Editor />);
    await editorName();
    await pressCopy("strat-3");
    expect(nameField().value).toBe("");
    await userEvent.click(createCopy());
    expect(within(naming()).getByRole("alert")).toHaveTextContent(/^Enter a name for the copy\.$/);
    expect(save).not.toHaveBeenCalled();
  });

  it("Cancel after a save that arrived without its answer lists the copy in the library", async () => {
    save.mockImplementationOnce(async (body) => {
      await serverSave(body);
      throw noAnswer();
    });
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    await within(naming()).findByRole("alert");
    await userEvent.click(within(naming()).getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("generic", { name: "Copy of Quiet pullbacks" })).toBeInTheDocument();
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "Copy of Quiet pullbacks"]);
  });

  it("waits, with both buttons disabled, while the copy is saved", async () => {
    let arrive = () => undefined as void;
    save.mockImplementationOnce(async (body) => {
      await new Promise<void>((resolve) => (arrive = resolve));
      return serverSave(body);
    });
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    expect(await within(naming()).findByRole("button", { name: "Creating copy…" })).toBeDisabled();
    expect(within(naming()).getByRole("button", { name: "Cancel" })).toBeDisabled();
    // Closing now would open the copy later, over whatever the person had gone on to.
    await userEvent.keyboard("{Escape}");
    expect(naming()).toBeInTheDocument();
    await act(async () => arrive());
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(save).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["the server's sentence", new ApiError("This workspace can't save strategies.", 403, { code: "forbidden" }), "This workspace can't save strategies."],
    ["that there was no answer", noAnswer(), "The server did not answer."],
  ])("a failed save keeps the dialog and the name, and gives %s", async (_what, error, sentence) => {
    save.mockRejectedValueOnce(error);
    render(<Editor />);
    await editorName();
    await pressCopy();
    await rename("My pullbacks");
    await userEvent.click(createCopy());
    const alert = await within(naming()).findByRole("alert");
    expect(alert.textContent).toBe(`Copying didn't finish. ${sentence}`);
    expect(nameField().value).toBe("My pullbacks");
    expect(names()).toEqual(["Leaders", "Quiet pullbacks"]);
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("My pullbacks"));
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "My pullbacks"]);
  });

  it.each([
    ["the same name", "My pullbacks", 2],
    ["another name", "Patient pullbacks", 3],
  ])("a save that arrived without its answer stays one copy when pressed again with %s", async (_what, second, saves) => {
    save.mockImplementationOnce(async (body) => {
      await serverSave(body);
      throw noAnswer();
    });
    render(<Editor />);
    await editorName();
    await pressCopy();
    await rename("My pullbacks");
    await userEvent.click(createCopy());
    await within(naming()).findByRole("alert");
    if (second !== "My pullbacks") await rename(second);
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe(second));
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", second]);
    expect(save).toHaveBeenCalledTimes(saves);
    expect(new Set(save.mock.calls.map(([body]) => body.ir_id)).size).toBe(1);
  });

  /** Another strategy takes the ID of the first save, just before it arrives. */
  const takeFirstId = () =>
    save.mockImplementationOnce(async (body) => {
      stored.set(body.ir_id, { ...OPEN, name: "Someone else's", description: "Not this copy" } as V3Document);
      return serverSave(body);
    });
  const idsSaved = () => save.mock.calls.map(([body]) => body.ir_id as string);

  it("takes another ID when a different strategy has the new one, and opens the copy", async () => {
    takeFirstId();
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("Copy of Quiet pullbacks"));
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "Someone else's", "Copy of Quiet pullbacks"]);
    expect(new Set(idsSaved()).size).toBe(2);
    expect(save).toHaveBeenCalledTimes(2);
  });

  it("takes another ID when another workspace has the new one", async () => {
    // strategy_store.py `_check_access`; reading it back answers 404.
    const detail = "This strategy ID is already owned by another workspace.";
    save.mockRejectedValueOnce(new ApiError(detail, 409, { code: "conflict", detail }));
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("Copy of Quiet pullbacks"));
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "Copy of Quiet pullbacks"]);
    expect(new Set(idsSaved()).size).toBe(2);
  });

  it("keeps the ID it took, so a save under it that lost its answer stays one copy", async () => {
    takeFirstId();
    save.mockImplementationOnce(async (body) => {
      await serverSave(body);
      throw noAnswer();
    });
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    expect((await within(naming()).findByRole("alert")).textContent).toBe("Copying didn't finish. The server did not answer.");
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("Copy of Quiet pullbacks"));
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "Someone else's", "Copy of Quiet pullbacks"]);
    const [first, second, third] = idsSaved();
    expect(second).not.toBe(first);
    expect(third).toBe(second);
  });

  it("a read-back that fails some other way makes no second copy", async () => {
    save.mockImplementationOnce(async (body) => {
      await serverSave(body);
      throw noAnswer();
    });
    render(<Editor />);
    await editorName();
    await pressCopy();
    await userEvent.click(createCopy());
    await within(naming()).findByRole("alert");
    (fetchBacktestSpecDetail as jest.Mock).mockRejectedValueOnce(noAnswer());
    await userEvent.click(createCopy());
    await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
    await within(naming()).findByRole("alert");
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("Copy of Quiet pullbacks"));
    expect(names()).toEqual(["Leaders", "Quiet pullbacks", "Copy of Quiet pullbacks"]);
    expect(new Set(idsSaved()).size).toBe(1);
  });

  it("keeps the open strategy's unsaved edits, and offers them when it is reopened", async () => {
    render(<Editor />);
    const field = await editorName();
    fireEvent.change(field, { target: { value: "Leaders, edited" } });
    fireEvent.blur(field);
    await pressCopy();
    await userEvent.click(createCopy());
    await waitFor(async () => expect((await editorName()).value).toBe("Copy of Quiet pullbacks"));
    expect(readDraft("strat-1")?.doc.name).toBe("Leaders, edited");
    expect(stored.get("strat-1")).toEqual(OPEN);
    await userEvent.click(screen.getByRole("button", { name: "Go back to Leaders" }));
    expect(await screen.findByRole("button", { name: /^Restore/ })).toBeInTheDocument();
  });
});
