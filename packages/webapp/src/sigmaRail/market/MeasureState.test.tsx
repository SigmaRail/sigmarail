import { render, screen } from "@testing-library/react";

import { MeasureState } from "./MeasureState";

it("gives a screen reader the whole sentence at every width, and never the short form as well", () => {
  render(<button type="button"><MeasureState words="Crossed below 50%." short="Crossed below" crossed /></button>);
  // The button is named by the sentence alone: the short form is hidden from a screen reader.
  expect(screen.getByRole("button", { name: "Crossed below 50%." })).toBeInTheDocument();
  const sentence = screen.getByTestId("measure-words");
  // On a wider screen the sentence leaves the layout but stays for a screen reader.
  expect(sentence.className.split(" ")).toContain("sm:sr-only");
  expect(sentence.className.split(" ")).not.toContain("sm:hidden");
  expect(screen.getByText("Crossed below")).toHaveAttribute("aria-hidden", "true");
});
