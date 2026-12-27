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
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { build, transform } from "esbuild";

const require = createRequire(import.meta.url);

const WEBAPP = join(dirname(fileURLToPath(import.meta.url)), "..");
const APPS = join(WEBAPP, "..", "mcp-server", "apps");
const MANIFEST = ".application-manifest.json";

const PLAIN_STYLE = `
:root { color-scheme: light dark; font: 14px/1.45 system-ui, sans-serif; }
body { margin: 0; padding: 12px; }
h1 { font-size: 16px; margin: 0 0 8px; }
h2 { font-size: 14px; margin: 0 0 8px; }
p { margin: 6px 0; }
section { border-top: 1px solid color-mix(in srgb, currentColor 25%, transparent); margin-top: 12px; padding-top: 12px; }
button { font: inherit; padding: 6px 12px; }
h3 { font-size: 13px; margin: 0 0 4px; }
figure { margin: 12px 0 0; }
figcaption { display: flex; flex-wrap: wrap; gap: 2px 14px; font-size: 13px; }
figcaption svg { margin-right: 6px; vertical-align: middle; }
.point { background: Canvas; color: CanvasText; border: 1px solid color-mix(in srgb, currentColor 40%, transparent); padding: 4px 8px; font-size: 12px; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: 6px 0 0; }
`;

/**
 * Studio's own styles for the files the panel is built from, so the panel reads as Studio does:
 * Studio's colours and Tailwind classes, without its fonts (files the page would have to fetch).
 */
async function studioStyle(files) {
  const postcss = require("postcss");
  const tailwind = require("tailwindcss");
  const config = require("tailwindcss/loadConfig")(join(WEBAPP, "tailwind.config.ts"));
  const source = readFileSync(join(WEBAPP, "src", "styles.css"), "utf8").replace(/@font-face\s*{[^}]*}/g, "");
  // The chat app sizes the panel to its content; Studio's full-height page would hide that size.
  const css = `${source}\nhtml, body, #root { height: auto; }\n`;
  const built = await postcss([tailwind({ ...config, content: files })]).process(css, { from: undefined });
  const minified = await transform(built.css, { loader: "css", minify: true, legalComments: "none" });
  return minified.code;
}

/** name: the panel's folder under the MCP server's apps and the name its address carries. */
const PANELS = [
  { name: "panel-test", title: "SigmaRail panel test", entry: "src/sigmaRail/chatPanels/panelTest/main.ts", style: async () => PLAIN_STYLE },
  {
    name: "strategy-change",
    title: "SigmaRail strategy changes",
    entry: "src/sigmaRail/chatPanels/strategyChange/main.tsx",
    style: studioStyle,
  },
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
    jsx: "automatic",
    tsconfig: join(WEBAPP, "..", "..", "tsconfig.base.json"),
    metafile: true,
    write: false,
    logLevel: "silent",
  });
  // A closing tag inside the script or the styles would end the element early.
  const script = bundled.outputFiles[0].text.replace(/<\/(script)/gi, "<\\/$1");
  // Only the panel's own source carries its classes; a package's code is not read for them.
  const files = Object.keys(bundled.metafile.inputs)
    .filter((input) => !input.includes("node_modules"))
    .sort()
    .map((input) => join(WEBAPP, input));
  const style = (await panel.style(files)).replace(/<\/(style)/gi, "<\\/$1");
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
