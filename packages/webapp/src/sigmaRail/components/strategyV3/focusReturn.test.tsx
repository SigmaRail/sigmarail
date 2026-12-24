import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { Dialog, DialogContent, DialogTitle } from "@sb/webapp-core/components/ui/dialog";
import { useFocusReturn } from "./focusReturn";

function Asked({ onClose }: { onClose: () => void }) {
  const focusReturn = useFocusReturn();
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent aria-describedby={undefined} {...focusReturn}>
        <DialogTitle>Asked</DialogTitle>
      </DialogContent>
    </Dialog>
  );
}

function Page() {
  const [open, setOpen] = useState(false);
  const [removed, setRemoved] = useState(false);
  return (
    <>
      <input data-focus-home="page" aria-label="Name" />
      <button type="button">Other</button>
      {removed ? null : <button type="button" onClick={() => setOpen(true)}><span>Edit</span></button>}
      <input aria-label="Search" onKeyDown={(event) => event.key === "Enter" && setOpen(true)} />
      {open ? <Asked onClose={() => setOpen(false)} /> : null}
      <button type="button" data-testid="remove" onClick={() => setRemoved(true)} />
    </>
  );
}

const name = () => screen.getByRole("textbox", { name: "Name" });
const close = async () => {
  await screen.findByRole("dialog", { name: "Asked" });
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  // Radix gives focus back in a timeout after the dialog has gone.
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(screen.queryByRole("dialog")).toBeNull();
};

// Safari focuses no button on a click or tap; fireEvent.click doesn't either.
test("a button clicked without being focused has focus when its dialog closes, not the page's name", async () => {
  render(<Page />);
  expect(document.body).toHaveFocus();
  fireEvent.click(screen.getByText("Edit"));
  await close();
  expect(screen.getByRole("button", { name: "Edit" })).toHaveFocus();
});

test("a control used from the keyboard has it, whatever was clicked before", async () => {
  render(<Page />);
  fireEvent.click(screen.getByRole("button", { name: "Other" }));
  const search = screen.getByRole("textbox", { name: "Search" });
  search.focus();
  fireEvent.keyDown(search, { key: "Enter" });
  await close();
  expect(search).toHaveFocus();
});

test("with the clicked button gone, the page's name has focus and the page doesn't scroll to it", async () => {
  render(<Page />);
  const focus = jest.spyOn(name(), "focus");
  fireEvent.click(screen.getByRole("button", { name: "Edit" }));
  await screen.findByRole("dialog", { name: "Asked" });
  // Behind the dialog, as when the answer changes the page.
  fireEvent.click(screen.getByTestId("remove"));
  await close();
  expect(name()).toHaveFocus();
  expect(focus.mock.calls).toEqual([[{ preventScroll: true }]]);
});
