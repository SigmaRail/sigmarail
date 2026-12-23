import { readdirSync, readFileSync, statSync } from "fs";
import { join, relative } from "path";

/**
 * #1402: every dialog has a 44 px close button in its top right corner. `DialogHeader` keeps clear
 * of it by itself, but a header that sets `p-` or `px-` replaces that padding, so it must say its
 * own `pr-` of 48 px or more. This reads every header in the web app and its libraries.
 */
const PACKAGES = join(__dirname, "../../../..");
const CLEAR = 12; // 48 px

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

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    if (name === "node_modules" || name === "__tests__") return [];
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return name.endsWith(".tsx") && !/\.(test|spec|stories)\.tsx$/.test(name) ? [path] : [];
  });
}

it("every dialog header keeps its text clear of the close button (#1402)", () => {
  const libs = join(PACKAGES, "webapp-libs");
  const roots = [join(PACKAGES, "webapp/src"), ...readdirSync(libs).map((lib) => join(libs, lib, "src"))];
  const files = roots.filter((dir) => statSync(dir, { throwIfNoEntry: false })?.isDirectory()).flatMap(sources);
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
