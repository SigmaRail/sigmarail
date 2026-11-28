import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { rest } from "msw";
import { server } from "@sb/webapp-api-client/tests/mocks/server";
import { CanonicalSlotsEditor, emptyCanonicalStrategy } from "./CanonicalSlotsEditor";
import type { CanonicalStrategyDocument } from "./CanonicalSlotsEditor";

function Harness({ onDocument }: { onDocument?: (document: CanonicalStrategyDocument) => void }) {
  const [document, setDocument] = useState(() => emptyCanonicalStrategy("Test strategy"));
  return <CanonicalSlotsEditor document={document} onChange={(next) => { setDocument(next); onDocument?.(next); }} />;
}

describe("canonical five-slot rule composition", () => {
  beforeEach(() => {
    server.use(rest.get("*/api/screens/fields", (_request, response, context) => response(context.json({ fields: [] }))));
  });

  it("authors SPY membership from a typed expression and a catalog action", () => {
    let saved: CanonicalStrategyDocument | undefined;
    render(<Harness onDocument={(document) => { saved = document; }} />);
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));

    expect(screen.getByRole("heading", { name: "Compose universe rule" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Apply rule" })).toBeDisabled();

    fireEvent.change(screen.getByRole("textbox", { name: "Rule name" }), { target: { value: "SPY membership" } });
    fireEvent.click(screen.getByRole("button", { name: "+ condition" }));
    expect(screen.getByRole("button", { name: "Apply rule" })).toBeDisabled();
    fireEvent.click(screen.getByRole("combobox", { name: "Condition kind" }));
    fireEvent.click(screen.getByRole("option", { name: "ticker is in list" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Ticker list" }), { target: { value: "SPY" } });
    fireEvent.click(screen.getByRole("combobox", { name: "Add expression action" }));
    fireEvent.click(screen.getByRole("option", { name: /Include candidate/ }));
    fireEvent.click(screen.getByRole("button", { name: "Apply rule" }));

    expect(screen.getByText("SPY membership")).toBeVisible();
    expect(screen.getByText(/when ticker in \{SPY\}/)).toBeVisible();
    expect(screen.getByText(/include candidate/)).toBeVisible();
    expect(saved?.slots.universe.rules[0]?.when).toEqual({ type: "in_tickers", tickers: ["SPY"] });
  });

  it("starts with all slots empty and no implicit risk selection", () => {
    const document: CanonicalStrategyDocument = emptyCanonicalStrategy("Empty");
    expect(Object.values(document.slots).every((slot) => slot.rules.length === 0)).toBe(true);
    expect(document.slots.risk.mode).toBeNull();
  });

  it("offers only canonical portfolio actions with explicit target sizing", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Portfolio" }));
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));
    fireEvent.click(screen.getByRole("combobox", { name: "Add expression action" }));
    expect(screen.getByRole("option", { name: /Set target weight/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /Enter position/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Add to position/ })).not.toBeInTheDocument();
  });

  it("limits expression units to those declared for the active slot", () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "+ Add rule" }));
    fireEvent.click(screen.getByRole("button", { name: "+ condition" }));
    fireEvent.click(screen.getByRole("combobox", { name: "Condition kind" }));

    expect(screen.getByRole("option", { name: "comparison" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "between" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "col_gte" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("option", { name: "comparison" }));
    fireEvent.click(screen.getAllByRole("combobox", { name: "Operand kind" })[0]);

    expect(screen.getByRole("option", { name: "col" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "pos" })).not.toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "ref" })).not.toBeInTheDocument();
  });
});
