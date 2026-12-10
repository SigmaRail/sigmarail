import { tourForPage } from "./LearnSidecar";

const walk = { id: "example-walk", steps: [{ route: "/en/strategies/x", target: "a", topic: "glossary:a" }] };
const deploy = { id: "deploy-walk", steps: [{ route: "/en/deploy", target: "deploy:header", topic: "glossary:paper_trading" }] };

describe("The tour Learn offers (#883)", () => {
  it("offers the tour that starts on this page", () => {
    expect(tourForPage([walk, deploy], "/en/deploy")?.id).toBe("deploy-walk");
  });

  it("offers the example walk anywhere else", () => {
    expect(tourForPage([walk, deploy], "/en/screens")?.id).toBe("example-walk");
    expect(tourForPage([], "/en/deploy")).toBeUndefined();
  });
});
