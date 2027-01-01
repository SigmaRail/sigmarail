import { readdirSync, readFileSync } from "fs";
import { join } from "path";

// Market is about the market only (issue 1654): nothing on it comes from a deployment.
describe("Market reads nothing of a deployment", () => {
  const source = (file: string) => readFileSync(join(__dirname, file), "utf8");
  const tabs = "../components/workbench/market";
  const files = readdirSync(join(__dirname, tabs)).filter((file) => !file.includes(".test."));
  it.each(["../components/workbench/MarketView.tsx", "useMarketData.ts", "words.ts", ...files.map((file) => `${tabs}/${file}`)])("%s imports no deployment code and names none", (file) => {
    const text = source(file);
    expect(text).not.toMatch(/from "[^"]*(dashboard\/|paperDeployments|PromotePanel)/);
    expect(text).not.toMatch(/deployment/i);
  });
});
