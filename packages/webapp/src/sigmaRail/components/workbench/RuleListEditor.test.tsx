import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { RuleListEditor } from "./RuleListEditor";
import type { RuleSpec } from "../../lib/rulesAst";

jest.mock("../../lib/slotFieldCatalog", () => ({
  usePositionBindings: () => [],
  usePcmBindings: () => [],
}));

function Harness() {
  const [rules, setRules] = useState<RuleSpec[]>([]);
  return <RuleListEditor rules={rules} onChangeRules={setRules} slot="risk" />;
}

describe("RuleListEditor composition flow", () => {
  it("keeps a newly added inert rule visible and opens its expression editor", () => {
    render(<Harness />);

    fireEvent.click(screen.getByRole("button", { name: "+ rule" }));

    expect(screen.getByRole("textbox", { name: "Rule name" })).toBeVisible();
    expect(screen.getByText("when:")).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Add risk effect" })).toBeVisible();
    expect(screen.getByRole("button", { name: "+ rule" })).toBeVisible();
  });

  it("does not insert a risk action before the user chooses one from the catalog", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "+ rule" }));

    expect(screen.queryByRole("button", { name: "Remove action" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Add risk effect" })).toBeVisible();
  });

  it("adds a catalog action only after an explicit effect selection", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "+ rule" }));
    fireEvent.click(screen.getByRole("combobox", { name: "Add risk effect" }));
    fireEvent.click(screen.getByRole("option", { name: /^Trim/ }));

    expect(screen.getByRole("button", { name: "Remove action" })).toBeVisible();
    expect(screen.getByRole("combobox", { name: "Action" })).toHaveTextContent("Trim");
    expect(screen.getByLabelText("Fraction")).toBeVisible();
  });
});
