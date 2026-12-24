import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ComponentProps } from "react";
import { ScreenPickerDialog } from "./ScreenPickerDialog";

/** The screen picker's catalog states in the shared form (#1000). */

function picker(props: Partial<ComponentProps<typeof ScreenPickerDialog>>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ScreenPickerDialog
          isOpen
          onClose={() => {}}
          templates={[]}
          screens={[]}
          onSelectTemplate={() => {}}
          onSelectScreen={() => {}}
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("ScreenPickerDialog states (#1000)", () => {
  it("says it is loading the screen catalog", () => {
    picker({ templatesLoading: true, screensLoading: true });
    expect(screen.getByTestId("picker-loading")).toHaveTextContent(/^Loading the screen catalog…$/);
  });

  it("names a failed built-in list, with Try again that asks again", () => {
    const onRetryTemplates = jest.fn();
    picker({ templatesError: "The server took too long to answer.", onRetryTemplates });
    const failed = screen.getByTestId("picker-templates-error");
    expect(failed).toHaveTextContent(/^Couldn't load the built-in screens\. The server took too long to answer\.Try again$/);
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(onRetryTemplates).toHaveBeenCalledTimes(1);
  });

  it("names a failed saved list, with Try again that asks again", () => {
    const onRetryLoad = jest.fn();
    picker({ screensError: "The server isn't available right now.", onRetryLoad });
    const failed = screen.getByTestId("picker-screens-error");
    expect(failed).toHaveTextContent(/^Couldn't load your saved screens\. The server isn't available right now\.Try again$/);
    fireEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(onRetryLoad).toHaveBeenCalledTimes(1);
  });

  it("says an empty catalog in one sentence", () => {
    picker({});
    expect(screen.getByTestId("picker-empty")).toHaveTextContent(/^No screens are available yet\.$/);
  });
});
