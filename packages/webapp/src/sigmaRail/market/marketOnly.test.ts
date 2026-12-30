import { readFileSync } from "fs";
import { join } from "path";

// Market is about the market only (issue 1654): nothing on it comes from a deployment.
describe("Market reads nothing of a deployment", () => {
  const source = (file: string) => readFileSync(join(__dirname, file), "utf8");
  it.each(["../components/workbench/MarketView.tsx", "useMarketData.ts"])("%s imports no deployment code and names none", (file) => {
    const text = source(file);
    expect(text).not.toMatch(/from "[^"]*(dashboard\/|paperDeployments|PromotePanel)/);
    expect(text).not.toMatch(/deployment/i);
  });
});
