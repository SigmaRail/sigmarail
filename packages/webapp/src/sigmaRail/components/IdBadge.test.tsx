import { act, fireEvent, render, screen } from "@testing-library/react";
import { ID_LABEL, IdBadge, shortId, type IdKind } from "./IdBadge";
import { ServedNameText } from "./ServedNameText";

const RUN = "3f2a1c9e-77b0-4d3e-9a1b-a1b2c3d4e5f6";

describe("the one id control (#1004)", () => {
  it("labels each kind with the page's own word and shows the first 8 characters, the full id in the hover", () => {
    const kinds: IdKind[] = ["backtest", "strategy", "version", "deployment", "trade"];
    expect(kinds.map((k) => ID_LABEL[k])).toEqual(["Backtest", "Strategy", "Version", "Deployment", "Trade"]);
    render(<IdBadge kind="backtest" id={RUN} />);
    const badge = screen.getByTestId("id-badge-backtest");
    expect(badge).toHaveTextContent(/^Backtest3f2a1c9eCopy$/);
    expect(badge).toHaveAttribute("title", `Backtest id: ${RUN}`);
  });

  it("shows a strategy's slug whole, cut with … only past 24 characters (designer, #1004)", () => {
    expect(shortId("strat-mxihhgzg-t832", "strategy")).toBe("strat-mxihhgzg-t832");
    expect(shortId("research-964-momentum-breakout-v2", "strategy")).toBe("research-964-momentum-b…");
    expect(shortId("242584167e4c9a", "version")).toBe("24258416");
  });

  it("copies the full id, not the shown part", async () => {
    const writeText = jest.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<IdBadge kind="version" id="ccbf2f04a1b2c3d4e5f6" />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Copy version id" }));
    });
    expect(writeText).toHaveBeenCalledWith("ccbf2f04a1b2c3d4e5f6");
    expect(screen.getByRole("button", { name: "Version id copied" })).toBeTruthy();
  });

  it("shows nothing for a missing id", () => {
    const { container } = render(<IdBadge kind="trade" id={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("a served name on the page (#1004)", () => {
  it("shows the title with the exact name in the hover", () => {
    render(<ServedNameText name={{ text: "Set a stop", exact: "set_stop", source: "title" }} />);
    expect(screen.getByText("Set a stop")).toHaveAttribute("title", "Exact name: set_stop");
  });

  it("shows a name with no plain name yet in code style, marked, so it reads apart from its neighbours", () => {
    const { container } = render(<ServedNameText name={{ text: "lag", exact: "lag", source: "none" }} />);
    expect(container).toHaveTextContent(/^lag \(no plain name yet\)$/);
    expect(container.querySelector("code")).toHaveTextContent("lag");
  });
});
