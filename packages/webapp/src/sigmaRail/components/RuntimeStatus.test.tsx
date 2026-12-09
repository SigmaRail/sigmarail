import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { authenticatedFetch } from "../api/authenticatedFetch";
import { RuntimeStatus } from "./RuntimeStatus";

jest.mock("../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));
let mockCurrentUser: { id: string } | null = { id: "u1" };
jest.mock("@sb/webapp-api-client/providers", () => ({ useCommonQuery: () => ({ data: { currentUser: mockCurrentUser } }) }));

const build = { revision: "abc123", branch: "feat/x", source_tree: "/repo" };
const api = { ...build, container: "api", image: "img", ports: { container: "5000", published: "5001" }, tailscale: { host: "h", port: "1", target: "t" } };
const ui = { ...build, process: { pid: 1, port: 4300 }, tailscale: {} };

function serve(apiIdentity: object, uiIdentity: object) {
  (authenticatedFetch as jest.Mock).mockImplementation(async (url: string) => ({
    ok: true,
    status: 200,
    json: async () => (url.startsWith("/api/") ? apiIdentity : uiIdentity),
  }));
}

describe("RuntimeStatus (#715 C9)", () => {
  afterEach(() => {
    (authenticatedFetch as jest.Mock).mockReset();
    mockCurrentUser = { id: "u1" };
  });

  it("waits for the signed-in user before reading, so it never races the user query's token refresh", async () => {
    serve(api, ui);
    mockCurrentUser = null;
    const { rerender } = render(<RuntimeStatus />);
    expect(authenticatedFetch).not.toHaveBeenCalled();
    mockCurrentUser = { id: "u1" };
    rerender(<RuntimeStatus />);
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalledTimes(2));
    rerender(<RuntimeStatus />);
    expect(authenticatedFetch).toHaveBeenCalledTimes(2);
  });

  it("reads the identity once on load and shows a quiet Build while UI and API match", async () => {
    serve(api, ui);
    render(<RuntimeStatus />);
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalledTimes(2));
    const button = screen.getByTestId("runtime-status");
    expect(button.textContent).toBe("Build");
    expect(button.textContent).not.toMatch(/check/i);
  });

  it("warns only when the branches differ, and the panel shows both", async () => {
    serve(api, { ...ui, branch: "feat/y" });
    render(<RuntimeStatus />);
    await waitFor(() => expect(screen.getByTestId("runtime-status").textContent).toBe("UI and API builds differ"));
    fireEvent.click(screen.getByTestId("runtime-status"));
    expect(screen.getByText("UI and API run different branches")).toBeTruthy();
    expect(authenticatedFetch).toHaveBeenCalledTimes(2);
  });

  it("stays a quiet Build when the UI is ahead of the API on the same branch, from another folder", async () => {
    serve(api, { ...ui, revision: "def456", source_tree: "/elsewhere" });
    render(<RuntimeStatus />);
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalledTimes(2));
    fireEvent.click(screen.getByTestId("runtime-status"));
    expect(await screen.findByText(/Same branch; the UI is at a different revision/)).toBeTruthy();
    expect(screen.getByTestId("runtime-status").textContent).toBe("Build");
    expect(screen.getByText("def456").getAttribute("title")).toBe("def456");
  });

  it("closes on Escape, a click outside, or its ✕, and keeps Escape from reaching the page (#688 review)", async () => {
    serve(api, { ...ui, revision: "def4567890abcdef", source_tree: "/Users/x/repo" });
    const pageEscape = jest.fn();
    render(
      <div onKeyDown={(e) => e.key === "Escape" && pageEscape()}>
        <RuntimeStatus />
        <button type="button">Save</button>
      </div>,
    );
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalledTimes(2));
    const button = screen.getByTestId("runtime-status");
    const panel = () => screen.queryByRole("region", { name: "Runtime identity" });

    fireEvent.click(button);
    // Status comes first; revisions show 8 characters, with the full hash as the tooltip.
    expect(panel()!.querySelector("p")!.textContent).toMatch(/^Same branch/);
    expect(screen.getByText("def45678").getAttribute("title")).toBe("def4567890abcdef");
    expect(screen.getByText("Serve config").closest("details")).not.toBeNull();
    fireEvent.keyDown(button, { key: "Escape" });
    expect(panel()).toBeNull();
    expect(pageEscape).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(button);

    fireEvent.click(button);
    fireEvent.pointerDown(screen.getByRole("button", { name: "Save" }));
    expect(panel()).toBeNull();

    fireEvent.click(button);
    fireEvent.pointerDown(panel()!);
    expect(panel()).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close build identity" }));
    expect(panel()).toBeNull();
  });

  it("stays a quiet Build when the identity can't be read", async () => {
    (authenticatedFetch as jest.Mock).mockRejectedValue(new Error("offline"));
    render(<RuntimeStatus />);
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalled());
    expect(screen.getByTestId("runtime-status").textContent).toBe("Build");
  });
});
