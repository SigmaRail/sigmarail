import { execFileSync } from "child_process";
import { readFileSync } from "fs";
import { join } from "path";

/**
 * The chat panels the MCP server ships (ADR 0144 rule 6): each is one built file, committed beside
 * its manifest, that is what the source builds, loads nothing, and names only its own tools.
 */
const WEBAPP = join(__dirname, "..", "..", "..");
const APPS = join(WEBAPP, "..", "mcp-server", "apps");

const TOOLS: Record<string, string[]> = {
  "panel-test": ["ShowSigmaRailPanelTest", "GetSigmaRailReadiness", "EditSigmaRailStrategy"],
  "strategy-change": ["TrySigmaRailStrategyEdit", "EditSigmaRailStrategy"],
};

it("each committed panel is what its source builds", () => {
  execFileSync("node", ["scripts/build-chat-panels.mjs", "--check"], { cwd: WEBAPP, stdio: "pipe" });
});

describe.each(Object.keys(TOOLS))("%s", (name) => {
  const html = readFileSync(join(APPS, name, "index.html"), "utf8");
  const manifest = JSON.parse(readFileSync(join(APPS, name, ".application-manifest.json"), "utf8"));

  it("loads nothing: one inline script, one inline style, and no element that fetches", () => {
    // The script may hold "<script>" as text; only "</script" could end it, and the build escapes that.
    const start = html.indexOf("\n<script>");
    const page = html.slice(0, start);
    const [script, ...rest] = html.slice(start + "\n<script>".length).split("</script>");
    expect(rest).toEqual(["\n</body>\n</html>\n"]);
    expect(script).not.toMatch(/<\/script/i);
    const elements = [...page.matchAll(/<([a-z]+)\b[^>]*>/gi)].map((match) => match[0]);
    expect(elements).toEqual([
      '<html lang="en">',
      "<head>",
      '<meta charset="utf-8">',
      '<meta name="viewport" content="width=device-width, initial-scale=1">',
      "<title>",
      "<style>",
      "<body>",
      '<div id="root">',
    ]);
    expect(page).not.toMatch(/@import|url\(\s*["']?(?:https?:)?\/\//);
    expect(script).not.toMatch(/\b(?:fetch|XMLHttpRequest|WebSocket|EventSource|importScripts)\s*\(\s*["'`]https?:/);
  });

  it("names exactly its own tools, and is the panel its address names", () => {
    expect(manifest.name).toBe(name);
    expect(manifest.resource).toBe("index.html");
    expect(manifest.csp).toBeUndefined();
    expect(manifest.operations.flatMap((operation: { tools: { name: string }[] }) => operation.tools.map((tool) => tool.name))).toEqual(
      TOOLS[name],
    );
  });
});
