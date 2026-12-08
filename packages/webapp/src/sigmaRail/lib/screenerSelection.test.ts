import type { UniverseQueryV1 } from "../types";
import { astToWhere } from "./screenAst";
import { arrivalSelection, selectionAddress, type ScreenerSelection } from "./screenerSelection";
import { buildScreenerSearch, readScreenerState } from "./screenerUrl";

/** The address the first sync writes for an arrival address, before anything has loaded. */
function firstSync(search: string): string {
  const arrival = arrivalSelection(search);
  const url = readScreenerState(search);
  const selection: ScreenerSelection = {
    source: arrival.source,
    preset: null,
    templateId: arrival.templateId,
    savedScreenId: null,
    pendingScreenId: arrival.pendingScreenId,
    edited: arrival.edited,
    // Nothing has loaded and the screener has not reported a spec.
    spec: null,
  };
  return buildScreenerSearch({ ...selectionAddress(selection, url.where), asOf: url.asOf, view: url.view });
}

describe("the address keeps the screen while it loads (#417)", () => {
  it.each([
    "template=high_rs&view=list",
    "template=high_rs&as_of=2024-12-31&view=grid",
    "screen=7&view=list",
    "template=high_rs&g=all&f.0=close>=5&view=list",
    "screen=7&g=all&f.0=rs_rating>=80&f.1=not(sector='Utilities')",
  ])("a reload of ?%s keeps it as it is", (search) => {
    expect(firstSync(search)).toBe(search);
  });

  it("starts on the template the address names, not on no screen", () => {
    expect(arrivalSelection("?template=high_rs&view=list")).toEqual({
      source: "ir",
      templateId: "high_rs",
      pendingScreenId: null,
      edited: false,
    });
    expect(arrivalSelection("?saved=7").pendingScreenId).toBe("7");
    expect(arrivalSelection("?view=list")).toMatchObject({ source: "preset", templateId: null, edited: false });
  });

  const base: ScreenerSelection = {
    source: "ir",
    preset: null,
    templateId: "high_rs",
    savedScreenId: null,
    pendingScreenId: null,
    edited: false,
    spec: null,
  };
  const edit = {
    version: 1,
    from: "daily_screener",
    where: astToWhere({ type: "all", items: [{ type: "gte", left: { type: "col", name: "eps_rating" }, right: { type: "lit", value: 90 } }] }),
  } as unknown as UniverseQueryV1;
  const addressTree = readScreenerState("g=all&f.0=close>=5").where;

  it("carries the screener's reported tree once the screen is altered", () => {
    const address = selectionAddress({ ...base, edited: true, spec: edit }, addressTree);
    expect(buildScreenerSearch(address)).toBe("template=high_rs&g=all&f.0=eps_rating>=90");
  });

  it("changes only when the user changes the screen: a chosen screen drops the old tree", () => {
    // selectTemplate / selectSavedScreen clear `edited`: the address then carries the reference alone.
    expect(buildScreenerSearch(selectionAddress({ ...base, templateId: "canslim" }, addressTree))).toBe("template=canslim");
    expect(
      buildScreenerSearch(selectionAddress({ ...base, source: "ir", templateId: null, savedScreenId: 12 }, addressTree)),
    ).toBe("screen=12");
  });
});
