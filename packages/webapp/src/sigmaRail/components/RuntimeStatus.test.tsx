import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { authenticatedFetch } from "../api/authenticatedFetch";
import { RuntimeStatus } from "./RuntimeStatus";

jest.mock("../api/authenticatedFetch", () => ({ authenticatedFetch: jest.fn() }));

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
  afterEach(() => (authenticatedFetch as jest.Mock).mockReset());

  it("reads the identity once on load and shows a quiet Build while UI and API match", async () => {
    serve(api, ui);
    render(<RuntimeStatus />);
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalledTimes(2));
    const button = screen.getByTestId("runtime-status");
    expect(button.textContent).toBe("Build");
    expect(button.textContent).not.toMatch(/check/i);
  });

  it("says the builds differ when they do, and the panel shows both", async () => {
    serve(api, { ...ui, revision: "def456" });
    render(<RuntimeStatus />);
    await waitFor(() => expect(screen.getByTestId("runtime-status").textContent).toBe("UI and API builds differ"));
    fireEvent.click(screen.getByTestId("runtime-status"));
    expect(screen.getByText("UI and API build identities differ")).toBeTruthy();
    expect(authenticatedFetch).toHaveBeenCalledTimes(2);
  });

  it("stays a quiet Build when the identity can't be read", async () => {
    (authenticatedFetch as jest.Mock).mockRejectedValue(new Error("offline"));
    render(<RuntimeStatus />);
    await waitFor(() => expect(authenticatedFetch).toHaveBeenCalled());
    expect(screen.getByTestId("runtime-status").textContent).toBe("Build");
  });
});
