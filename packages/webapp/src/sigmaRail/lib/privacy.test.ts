import { HIDDEN, isPrivate, ownMoney, ownShares, ownText, setPrivate } from "./privacy";

afterEach(() => setPrivate(false));

describe("Private (issue 1654)", () => {
  it("off: the person's amounts and share counts are written as Studio writes them", () => {
    expect(isPrivate()).toBe(false);
    expect(ownMoney(110200)).toBe("$110,200");
    expect(ownMoney(-52.5, { digits: 2, sign: "always" })).toBe("−$52.50");
    expect(ownShares(120)).toBe("120");
    expect(ownText("the order to sell 5 shares for $1,250.50")).toBe("the order to sell 5 shares for $1,250.50");
  });
  it("on: an amount and a share count are a neutral mask, never 0 and never unknown", () => {
    setPrivate(true);
    expect(ownMoney(110200)).toBe(HIDDEN);
    expect(ownMoney(0)).toBe(HIDDEN);
    expect(ownShares(120)).toBe(HIDDEN);
    expect(HIDDEN).toBe("Hidden");
  });
  it("on: a missing amount still reads as missing, so hidden never stands for no data", () => {
    setPrivate(true);
    expect(ownMoney(null)).toBe("—");
    expect(ownShares(undefined)).toBe("—");
  });
  it("on: amounts and share counts inside a sentence are taken out", () => {
    setPrivate(true);
    expect(ownText("the order to sell 5 shares for −$1,250.50 was refused")).toBe("the order to sell a hidden number of shares for a hidden amount was refused");
    expect(ownText("Skipped 2 sessions")).toBe("Skipped 2 sessions");
  });
  it("the choice is kept in this browser and read again when Studio loads", () => {
    setPrivate(true);
    expect(window.localStorage.getItem("sigmarail.dashboard.private")).toBe("1");
    jest.isolateModules(() => {
      expect(require("./privacy").isPrivate()).toBe(true);
    });
    setPrivate(false);
    expect(window.localStorage.getItem("sigmarail.dashboard.private")).toBeNull();
    jest.isolateModules(() => {
      expect(require("./privacy").isPrivate()).toBe(false);
    });
  });
});
