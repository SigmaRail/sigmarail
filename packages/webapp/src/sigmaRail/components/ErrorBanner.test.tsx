import { fireEvent, render, screen } from "@testing-library/react";
import { ErrorBanner } from "./RequestState";

describe("ErrorBanner (issue #470)", () => {
  it("says what doesn't work, with Try again and a way to close it", () => {
    const onRetry = jest.fn();
    const { rerender } = render(
      <ErrorBanner message="Couldn't load screen presets. The server took too long to answer." onRetry={onRetry} />,
    );
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/Couldn't load screen presets\. The server took too long to answer\./);
    expect(alert.textContent).not.toMatch(/Django|:8001|<html|Invalid JSON/);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "Close this message" }));
    expect(screen.queryByRole("alert")).toBeNull();
    // A different problem shows again.
    rerender(<ErrorBanner message="Couldn't load trading dates. The server isn't available right now." onRetry={onRetry} />);
    expect(screen.getByRole("alert").textContent).toMatch(/trading dates/);
  });

  it("says it is retrying while a retry runs", () => {
    render(<ErrorBanner message="Couldn't load screen templates." onRetry={jest.fn()} retrying />);
    expect((screen.getByRole("button", { name: "Trying again…" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
