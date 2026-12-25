/**
 * Builds each chat panel into the one file the MCP server serves (ADR 0144 rule 6): the page, its
 * script and its styles in a single index.html that loads nothing from anywhere else.
 *
 *   node scripts/build-chat-panels.mjs           writes packages/mcp-server/apps/<name>/index.html
 *                                                and the hash in its manifest
 *   node scripts/build-chat-panels.mjs --check   fails when a committed file is not what the source builds
 */
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { build } from "esbuild";

const WEBAPP = join(dirname(fileURLToPath(import.meta.url)), "..");
const APPS = join(WEBAPP, "..", "mcp-server", "apps");
const MANIFEST = ".application-manifest.json";

const PLAIN_STYLE = `
:root { color-scheme: light dark; font: 14px/1.45 system-ui, sans-serif; }
body { margin: 0; padding: 12px; }
h1 { font-size: 16px; margin: 0 0 8px; }
p { margin: 6px 0; }
section { border-top: 1px solid color-mix(in srgb, currentColor 25%, transparent); margin-top: 12px; padding-top: 12px; }
button { font: inherit; padding: 6px 12px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0 0; }
`;

/** name: the panel's folder under the MCP server's apps and the name its address carries. */
const PANELS = [
  { name: "panel-test", title: "SigmaRail panel test", entry: "src/sigmaRail/chatPanels/panelTest/main.ts", style: async () => PLAIN_STYLE },
];

async function page(panel) {
  const bundled = await build({
    absWorkingDir: WEBAPP,
    entryPoints: [panel.entry],
    bundle: true,
    format: "iife",
    minify: true,
    legalComments: "none",
    target: "es2020",
    define: { "process.env.NODE_ENV": '"production"' },
    write: false,
    logLevel: "silent",
  });
  // A closing tag inside the script or the styles would end the element early.
  const script = bundled.outputFiles[0].text.replace(/<\/(script)/gi, "<\\/$1");
  const style = (await panel.style()).replace(/<\/(style)/gi, "<\\/$1");
  return [
    "<!doctype html>",
    '<html lang="en">',
    "<head>",
    '<meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width, initial-scale=1">',
    `<title>${panel.title}</title>`,
    `<style>${style}</style>`,
    "</head>",
    "<body>",
    '<div id="root"></div>',
    `<script>${script}</script>`,
    "</body>",
    "</html>",
    "",
  ].join("\n");
}

const check = process.argv.includes("--check");
const stale = [];
for (const panel of PANELS) {
  const html = await page(panel);
  const manifestPath = join(APPS, panel.name, MANIFEST);
  const before = readFileSync(manifestPath, "utf8");
  const hash = createHash("sha256").update(html).digest("hex").slice(0, 16);
  const manifest = before.replace(/"hash": "[^"]*"/, `"hash": "${hash}"`);
  const htmlPath = join(APPS, panel.name, "index.html");
  if (check) {
    let committed = "";
    try {
      committed = readFileSync(htmlPath, "utf8");
    } catch {
      /* not built yet */
    }
    if (committed !== html || before !== manifest) stale.push(panel.name);
  } else {
    writeFileSync(htmlPath, html);
    writeFileSync(manifestPath, manifest);
    console.log(`${panel.name}: ${html.length} characters, hash ${hash}`);
  }
}
if (stale.length > 0) {
  console.error(`Not what the source builds: ${stale.join(", ")}. Run node scripts/build-chat-panels.mjs in packages/webapp.`);
  process.exit(1);
}
