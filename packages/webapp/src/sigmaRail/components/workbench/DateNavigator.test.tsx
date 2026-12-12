import { fireEvent, render, screen } from "@testing-library/react";
import { DateNavigator } from "./DateNavigator";

describe("the as-of date picker writes dates as every Studio page does (#1003 step 6)", () => {
  it("names the shown date in words on the button and to a screen reader", () => {
    render(<DateNavigator currentDate="2026-12-10" availableDates={["2026-12-10", "2026-12-09", "2026-01-02"]} onChangeDate={() => undefined} />);
    const button = screen.getByRole("button", { name: "Choose as-of date, currently 10 Dec 2026" });
    expect(button).toHaveTextContent("10 Dec 2026");
    expect(button).not.toHaveTextContent("2026-12-10");
  });

  it("says the loaded range in words when the picker opens", () => {
    render(<DateNavigator currentDate="2026-12-10" availableDates={["2026-12-10", "2026-12-09", "2026-01-02"]} onChangeDate={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: /Choose as-of date/ }));
    expect(screen.getByText(/2 Jan 2026 to 10 Dec 2026/)).toBeTruthy();
  });
});
