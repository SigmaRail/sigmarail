import { readdirSync, readFileSync, statSync } from "fs";
import { join, relative } from "path";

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

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "stories" ? [] : sources(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

it("no screen writes its own label for a button that repeats a failed request (#1402)", () => {
  const found = sources(ROOT)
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
