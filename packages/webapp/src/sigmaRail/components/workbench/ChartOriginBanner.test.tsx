import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { fetchBacktestSpecDetail } from "../../api/backtests";
import { fetchSavedScreens } from "../../api/screens";
import { ChartOriginBanner } from "./ChartOriginBanner";

jest.mock("../../api/backtests", () => ({ fetchBacktestSpecDetail: jest.fn() }));
jest.mock("../../api/screens", () => ({ fetchSavedScreens: jest.fn() }));
jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));

function renderBanner(node: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ChartOriginBanner (issue #473)", () => {
  it("names the strategy and its saved version, with a link back", async () => {
    jest.mocked(fetchBacktestSpecDetail).mockResolvedValue({
      ir_id: "rs-leaders",
      title: "RS leaders",
      last_saved: { source: "studio", user: { id: "1", email: "pat@example.com" }, at: "2026-12-07T15:30:00Z", content_hash: "3f2a91c0b7aa99" },
    } as never);
    renderBanner(<ChartOriginBanner origin={{ kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" }} />);
    expect(await screen.findByText(/^From strategy “RS leaders”, as saved .*2026.* by pat@example\.com$/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to the strategy" }).getAttribute("href")).toBe("/en/strategies/rs-leaders");
  });

  it("says when the strategy has been saved again since the link was made", async () => {
    jest.mocked(fetchBacktestSpecDetail).mockResolvedValue({
      ir_id: "rs-leaders",
      title: "RS leaders",
      last_saved: { source: "mcp", user: null, at: "2026-12-08T09:00:00Z", content_hash: "ffff" },
    } as never);
    renderBanner(<ChartOriginBanner origin={{ kind: "strategy", id: "rs-leaders", revision: "3f2a91c0b7aa" }} />);
    expect(await screen.findByText(/as saved earlier \(it has been saved again since\)/)).toBeTruthy();
  });

  it("names the saved screen, with a link back", async () => {
    jest.mocked(fetchSavedScreens).mockResolvedValue({ screens: [{ id: 42, name: "Breakouts" }] } as never);
    renderBanner(<ChartOriginBanner origin={{ kind: "screen", id: "42" }} />);
    expect(await screen.findByText("From screen “Breakouts”")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to the screen" }).getAttribute("href")).toBe("/en/screens?screen=42");
  });
});
