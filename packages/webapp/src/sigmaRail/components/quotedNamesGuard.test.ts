import { readFileSync } from "fs";
import { join, relative } from "path";

import { NOT_ON_SCREEN, sourceFiles } from "./sourceFiles";

/**
 * #1402: a name, title or label quoted in text a person reads is in curly quotes. Straight quotes
 * stay in code, formulas and files.
 */
const ROOT = join(__dirname, "..");
/** What these write is read by an agent or a spreadsheet. */
const NOT_READ_BY_A_PERSON = ["lib/studioAgentBridge.ts", "lib/webmcpProvider.ts", "lib/watchlistStore.ts"];
// A value filled into a sentence between straight quotes, in a template or in JSX.
const STRAIGHT = /(^|[`\s])"\$?\{[^}\n]+\}"/gm;

function straightQuotes(text: string): number[] {
  return [...text.matchAll(STRAIGHT)].map((match) => text.slice(0, match.index! + match[1].length).split("\n").length);
}

it("no text a person reads puts a name in straight quotes (#1402)", () => {
  const found = sourceFiles(ROOT, NOT_ON_SCREEN)
    .filter((path) => !NOT_READ_BY_A_PERSON.includes(relative(ROOT, path)))
    .flatMap((path) => straightQuotes(readFileSync(path, "utf8")).map((line) => `${relative(ROOT, path)}:${line}`));
  expect(found).toEqual([]);
});

it("finds a quoted name in a template or in JSX, and leaves code alone", () => {
  expect(straightQuotes('confirm(`Delete "${p.label}"?`)')).toEqual([1]);
  expect(straightQuotes('{`"${name}" is not saved.`}')).toEqual([1]);
  expect(straightQuotes('<b>\n  Insert "{token}" here\n</b>')).toEqual([2]);
  expect(straightQuotes('root.querySelector(`[data-learn="${id}"]`)')).toEqual([]);
  expect(straightQuotes("`Delete “${p.label}”?`")).toEqual([]);
});
