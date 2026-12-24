import { readdirSync, readFileSync } from "fs";
import { join, relative } from "path";

import { sourceFiles } from "./sourceFiles";

/**
 * #1402: every dialog has a 44 px close button in its top right corner. `DialogHeader` keeps clear
 * of it by itself, but a header that sets `p-` or `px-` replaces that padding, so it must say its
 * own `pr-` of 48 px or more. This reads every header in the web app and its libraries. It sees only
 * classes written inside the tag before its first `>`, so not a constant, nor one after an arrow function.
 */
const PACKAGES = join(__dirname, "../../../..");
const CLEAR = 12; // 48 px
const NOT_READ = /^(node_modules|__tests__)$|\.(test|spec|stories)\.tsx?$/;

function coveredHeaders(text: string): number[] {
  return [...text.matchAll(/<DialogHeader\b([^>]*)>/g)]
    .filter((header) => {
      const classes = header[1]!.split(/[\s"'`{}()]+/);
      return classes.some((name) => {
        const own = /^((?:[\w-]+:)*)px?-/.exec(name);
        if (!own) return false;
        // At the same width: `sm:px-6` needs `sm:pr-12`, whatever a narrower width sets.
        return !classes.some((other) => other.startsWith(`${own[1]}pr-`) && Number(other.slice(own[1]!.length + 3)) >= CLEAR);
      });
    })
    .map((header) => text.slice(0, header.index).split("\n").length);
}

it("every dialog header keeps its text clear of the close button (#1402)", () => {
  const libs = join(PACKAGES, "webapp-libs");
  // A folder's own hidden files, such as .DS_Store, are no library.
  const names = readdirSync(libs).filter((name) => !name.startsWith("."));
  const roots = [join(PACKAGES, "webapp/src"), ...names.map((lib) => join(libs, lib, "src"))];
  const files = roots.flatMap((root) => sourceFiles(root, NOT_READ));
  const found = files.flatMap((path) => coveredHeaders(readFileSync(path, "utf8")).map((line) => `${relative(PACKAGES, path)}:${line}`));
  expect(found).toEqual([]);
});

it("finds a header that lost its clearance, at any width", () => {
  expect(coveredHeaders('<DialogHeader>')).toEqual([]);
  expect(coveredHeaders('<DialogHeader className="shrink-0">')).toEqual([]);
  expect(coveredHeaders('\n<DialogHeader\n  className="px-4 py-3">')).toEqual([2]);
  expect(coveredHeaders('<DialogHeader className="p-4">')).toEqual([1]);
  expect(coveredHeaders('<DialogHeader className={cn("p-4", open && "border-b")}>')).toEqual([1]);
  expect(coveredHeaders('<DialogHeader className="px-4 pr-8">')).toEqual([1]);
  expect(coveredHeaders('<DialogHeader className="px-4 pr-12 sm:pl-6">')).toEqual([]);
  expect(coveredHeaders('<DialogHeader className="px-4 pr-12 sm:px-6">')).toEqual([1]);
  expect(coveredHeaders('<DialogHeader className="px-4 pr-12 sm:px-6 sm:pr-14">')).toEqual([]);
});
