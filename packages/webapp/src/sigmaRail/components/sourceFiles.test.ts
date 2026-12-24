import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join, relative } from "path";

import { NOT_ON_SCREEN, sourceFiles } from "./sourceFiles";

let root: string;
beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), "source-files-"));
});
afterEach(() => rmSync(root, { recursive: true }));

it("lists TypeScript files in every folder, without what it is told to skip", () => {
  mkdirSync(join(root, "parts"));
  mkdirSync(join(root, "stories"));
  for (const name of ["a.ts", "a.test.ts", "notes.md", "parts/b.tsx", "parts/b.test.tsx", "stories/c.tsx"]) {
    writeFileSync(join(root, name), "");
  }
  const names = (skip: RegExp) => sourceFiles(root, skip).map((path) => relative(root, path)).sort();
  expect(names(NOT_ON_SCREEN)).toEqual(["a.ts", "parts/b.tsx"]);
  expect(names(/^parts$/)).toEqual(["a.test.ts", "a.ts", "stories/c.tsx"]);
});

it("fails when the folder is missing, or has no source files", () => {
  expect(() => sourceFiles(join(root, "moved"), NOT_ON_SCREEN)).toThrow("ENOENT");
  writeFileSync(join(root, "notes.md"), "");
  expect(() => sourceFiles(root, NOT_ON_SCREEN)).toThrow(`No source files in ${root}`);
});
