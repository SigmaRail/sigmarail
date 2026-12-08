import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { fetchAsOfRange, fetchFields, fetchSavedScreens, fetchTemplates, previewIr } from "../../api/screens";
import { ApiError } from "../../api/httpErrors";
import { SLOW_REQUEST_MS } from "../RequestState";
import { astToWhere } from "../../lib/screenAst";
import { ScreensView } from "./ScreensView";

jest.mock("@sb/webapp-core/hooks", () => ({ useGenerateLocalePath: () => (path: string) => `/en/${path}` }));
const mockSpec = {
  version: 1,
  from: "daily_screener",
  where: astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "close" }, right: { type: "lit", value: 1 } }] }),
};
jest.mock("../../api/screens", () => ({
  previewIr: jest.fn(),
  previewScreen: jest.fn().mockResolvedValue({ rows: [], count: 0 }),
  fetchAsOfRange: jest.fn(),
  fetchScreenSparklines: jest.fn().mockResolvedValue({ series: {} }),
  fetchTemplates: jest.fn(),
  fetchTemplate: jest.fn(async () => ({ id: "t1", spec: mockSpec })),
  fetchFields: jest.fn(),
  fetchSavedScreens: jest.fn(),
  createSavedScreen: jest.fn(),
  updateSavedScreen: jest.fn(),
}));
jest.mock("./FieldPickerProvider", () => ({ useFieldPicker: () => ({ openPicker: jest.fn() }) }));
jest.mock("./MembershipOverTime", () => ({ MembershipOverTime: () => null }));
jest.mock("./ScreenerMembershipHistory", () => ({ ScreenerMembershipHistory: () => null }));

const gatewayTimeout = () => new ApiError("Gateway Timeout", 504, null);

function renderScreens() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ScreensView initialAsOfDate="2026-12-07" onNavigateToChart={jest.fn()} loadedScreen={null} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  (fetchTemplates as jest.Mock).mockResolvedValue([{ id: "t1", label: "Leaders" }]);
  (fetchFields as jest.Mock).mockResolvedValue([]);
  (fetchSavedScreens as jest.Mock).mockResolvedValue({ screens: [] });
  (fetchAsOfRange as jest.Mock).mockResolvedValue(["2026-12-07"]);
  (previewIr as jest.Mock).mockResolvedValue({ rows: [{ ticker: "AAA", close: 10 }], count: 1 });
});

describe("Screens request states (#418)", () => {
  it("shows each failed page request with a Retry that asks again", async () => {
    (fetchFields as jest.Mock).mockRejectedValueOnce(gatewayTimeout());
    (fetchSavedScreens as jest.Mock).mockRejectedValueOnce(gatewayTimeout());
    renderScreens();
    const fields = await screen.findByTestId("screens-error-fields");
    expect(fields).toHaveTextContent("Could not load the fields for filters and columns");
    expect(await screen.findByTestId("screens-error-saved")).toHaveTextContent("Could not load your saved screens");
    expect(screen.queryByTestId("screens-error-templates")).toBeNull();
    fireEvent.click(within(fields).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByTestId("screens-error-fields")).toBeNull());
    expect(fetchFields).toHaveBeenCalledTimes(2);
  });

  it("says what it is still waiting for after a few seconds", async () => {
    jest.useFakeTimers();
    try {
      (fetchFields as jest.Mock).mockReturnValue(new Promise(() => undefined));
      (fetchSavedScreens as jest.Mock).mockReturnValue(new Promise(() => undefined));
      renderScreens();
      expect(screen.queryByTestId("screens-waiting")).toBeNull();
      await act(async () => {
        jest.advanceTimersByTime(SLOW_REQUEST_MS + 100);
      });
      expect(screen.getByTestId("screens-waiting")).toHaveTextContent(
        "Still waiting for the server to send the fields, your saved screens.",
      );
    } finally {
      jest.useRealTimers();
    }
  });

  it("shows a failed template list with a Retry", async () => {
    (fetchTemplates as jest.Mock).mockRejectedValueOnce(gatewayTimeout());
    renderScreens();
    const error = await screen.findByTestId("screens-error-templates");
    expect(error).toHaveTextContent("Could not load the built-in screens");
    fireEvent.click(within(error).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByTestId("screens-error-templates")).toBeNull());
    expect(fetchTemplates).toHaveBeenCalledTimes(2);
  });

  it("shows a failed date list with a Retry", async () => {
    (fetchAsOfRange as jest.Mock).mockRejectedValueOnce(gatewayTimeout());
    renderScreens();
    const error = await screen.findByTestId("screen-dates-error");
    fireEvent.click(within(error).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.queryByTestId("screen-dates-error")).toBeNull());
  });

  it("never shows a failed screen as 0 matches, and retries it", async () => {
    (previewIr as jest.Mock).mockRejectedValueOnce(gatewayTimeout());
    renderScreens();
    const error = await screen.findByTestId("screen-preview-error");
    expect(error).toHaveTextContent("The screen could not run");
    expect(screen.getByText("Not run")).toBeInTheDocument();
    expect(screen.queryByText("0 matches")).toBeNull();
    expect(screen.queryByText(/No candidates matched|No universe candidates matched/)).toBeNull();
    fireEvent.click(within(error).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("1 matches")).toBeInTheDocument();
  });
});
