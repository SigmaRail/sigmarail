import { readFileSync } from "fs";
import { join, relative } from "path";

import ts from "typescript";

import { NOT_ON_SCREEN, sourceFiles } from "./sourceFiles";

/**
 * #1402: a button that repeats a failed request takes its words from TryAgainButton, so no screen
 * writes its own. This reads every screen's source for the old words and for a copy of the new.
 */
const ROOT = join(__dirname, "..");
// A whole label, as a string or as text between tags, which may span lines in JSX.
const WHOLE_LABEL = /(["'>`}])\s*(Retry|Retrying…|Try again|Trying again…)( [a-z]+)?\s*(["'<`{])/g;
// The word at the end of a longer button text: "Couldn't count; retry".
const LAST_WORD = /\b[Rr]etry\s*<\/[Bb]utton>/g;

function ownLabels(text: string): number[] {
  const at = [...text.matchAll(WHOLE_LABEL), ...text.matchAll(LAST_WORD)].map((match) => match.index! + match[0].search(/\w/));
  return [...new Set(at)].sort((a, b) => a - b).map((offset) => text.slice(0, offset).split("\n").length);
}

/** The lines of sentences that say "retry", for a control that reads "Try again". Comments and code don't count. */
function retrySentences(text: string): number[] {
  if (!/retry/i.test(text)) return [];
  const file = ts.createSourceFile("screen.tsx", text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: number[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteralLike(node) || ts.isJsxText(node) || ts.isTemplateHead(node) || ts.isTemplateMiddleOrTemplateTail(node)) {
      const word = /\S\s+retry\b|\bretry\s+\S/i.exec(node.text);
      if (word) found.push(file.getLineAndCharacterOfPosition(node.getStart()).line + 1);
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return found;
}

it("no sentence on a screen says retry (#1402)", () => {
  const found = sourceFiles(ROOT, NOT_ON_SCREEN).flatMap((path) =>
    retrySentences(readFileSync(path, "utf8")).map((line) => `${relative(ROOT, path)}:${line}`),
  );
  expect(found).toEqual([]);
});

it("finds a sentence that says retry, and leaves comments and code alone", () => {
  expect(retrySentences('const why = "The strategy could not be checked; retry the check to run it.";')).toEqual([1]);
  expect(retrySentences("const why = `${name} failed; retry it.`;")).toEqual([1]);
  expect(retrySentences("const a = 1;\nconst b = <p>Something failed. Retry in a minute.</p>;")).toEqual([2]);
  expect(retrySentences('// retry the check\nconst b = <Row retry={retry} label={busy ? "a" : "b"} />;')).toEqual([]);
  expect(retrySentences('const options = { retry: false, key: "retry" };')).toEqual([]);
});

it("no screen writes its own label for a button that repeats a failed request (#1402)", () => {
  const found = sourceFiles(ROOT, NOT_ON_SCREEN)
    .filter((path) => !path.endsWith("/TryAgainButton.tsx"))
    .flatMap((path) => ownLabels(readFileSync(path, "utf8")).map((line) => `${relative(ROOT, path)}:${line}`));
  expect(found).toEqual([]);
});

it("finds a label however it is written, and leaves sentences alone", () => {
  expect(ownLabels("<Button>\n  Retry\n</Button>")).toEqual([2]);
  expect(ownLabels('{busy ? "Retrying…" : "Retry"}')).toEqual([1, 1]);
  expect(ownLabels("<button>Retry check</button>")).toEqual([1]);
  expect(ownLabels("<button>Couldn&rsquo;t count; retry</button>")).toEqual([1]);
  expect(ownLabels("<button>\n  Try again\n</button>")).toEqual([2]);
  expect(ownLabels('"Try again in a minute."')).toEqual([]);
  expect(ownLabels("<p>Something failed. Try again.</p>")).toEqual([]);
});
