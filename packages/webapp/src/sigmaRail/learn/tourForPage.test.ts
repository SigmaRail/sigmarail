import { tourForPage } from "./LearnSidecar";
import { DEPLOY_TOPICS, deployTour } from "./tours";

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

describe("The Deploy tour's order (Learning designer, #896)", () => {
  it("follows Skipped session with what a skip leaves working, before Stop", () => {
    const topics = deployTour("/en/deploy").steps.map((step) => step.topic);
    expect(topics.indexOf(DEPLOY_TOPICS.skippedOrders)).toBe(8);
    expect(topics[7]).toBe(DEPLOY_TOPICS.skipped);
    expect(topics[9]).toBe(DEPLOY_TOPICS.stop);
    expect(topics).toHaveLength(11);
  });
});
