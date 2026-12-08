import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { V3NameInput } from "./V3NameInput";

const field = () => screen.getByRole("textbox", { name: "Name" }) as HTMLInputElement;

describe("V3NameInput (issue #469)", () => {
  it("keeps every typed letter even when the document lags behind the keystrokes", async () => {
    // The owner never re-renders with the new name, like a slow or stale document update.
    const onCommit = jest.fn();
    render(<V3NameInput aria-label="Name" value="" onCommit={onCommit} />);
    await userEvent.setup({ delay: null }).type(field(), "name");
    expect(field().value).toBe("name");
    expect(onCommit.mock.calls.map(([n]) => n)).toEqual(["n", "na", "nam", "name"]);
  });

  it("doesn't step back when the document catches up one keystroke late", async () => {
    const { rerender } = render(<V3NameInput aria-label="Name" value="" onCommit={jest.fn()} />);
    await userEvent.setup({ delay: null }).type(field(), "name");
    rerender(<V3NameInput aria-label="Name" value="na" onCommit={jest.fn()} />);
    rerender(<V3NameInput aria-label="Name" value="nam" onCommit={jest.fn()} />);
    expect(field().value).toBe("name");
  });

  it("shows a name that came from elsewhere, even while it has focus", async () => {
    const { rerender } = render(<V3NameInput aria-label="Name" value="First" onCommit={jest.fn()} />);
    await userEvent.setup({ delay: null }).click(field());
    expect(document.activeElement).toBe(field());
    act(() => rerender(<V3NameInput aria-label="Name" value="Second strategy" onCommit={jest.fn()} />));
    expect(field().value).toBe("Second strategy");
  });

  it("shows the document's name again on blur", async () => {
    const user = userEvent.setup({ delay: null });
    const { rerender } = render(<V3NameInput aria-label="Name" value="" onCommit={jest.fn()} />);
    await user.type(field(), "abc");
    // The document kept a different name (for example, a merge chose another value).
    rerender(<V3NameInput aria-label="Name" value="abc" onCommit={jest.fn()} />);
    rerender(<V3NameInput aria-label="Name" value="Merged" onCommit={jest.fn()} />);
    await user.tab();
    expect(field().value).toBe("Merged");
  });

  it("ends a cut name in an ellipsis and shows it whole on hover (#548)", () => {
    render(<V3NameInput aria-label="Name" value="High Relative Strength (edited)" onCommit={jest.fn()} />);
    expect(field()).toHaveClass("text-ellipsis");
    expect(field()).toHaveAttribute("title", "High Relative Strength (edited)");
  });
});
