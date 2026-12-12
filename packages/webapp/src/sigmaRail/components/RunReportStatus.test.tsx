import { act, render, screen } from "@testing-library/react";
import { ApiError } from "../api/httpErrors";
import { REPORT_PREPARE_TRIES, retryReport, RunReportWaiting } from "./RunReportStatus";

describe("a finished run's report on its way (#860)", () => {
  afterEach(() => jest.useRealTimers());

  it("asks again only while the report is being prepared, for a bounded time", () => {
    const notReady = new ApiError("Unable to load run/report data", 404, null);
    expect(retryReport(0, notReady)).toBe(true);
    expect(retryReport(REPORT_PREPARE_TRIES, notReady)).toBe(false);
    expect(retryReport(0, new ApiError("The server ran into a problem.", 500, null))).toBe(false);
  });

  it("says what a long load waits for, with the seconds so far", () => {
    jest.useFakeTimers();
    render(<RunReportWaiting preparing={false} />);
    expect(screen.getByRole("status")).toHaveTextContent(/^Loading this run's report…$/);
    act(() => jest.advanceTimersByTime(5_000));
    expect(screen.getByRole("status")).toHaveTextContent(
      /^Loading this run's report…Waiting for the server to read this run's results, trades and daily values\. 5 s$/,
    );
  });

  it("names the preparing phase while the run's results are saved", () => {
    jest.useFakeTimers();
    render(<RunReportWaiting preparing />);
    act(() => jest.advanceTimersByTime(5_000));
    expect(screen.getByRole("status")).toHaveTextContent("Run finished. Preparing the report…");
    expect(screen.getByRole("status")).toHaveTextContent("Waiting for the run's results to be saved");
  });
});
