import { readdirSync, statSync } from "fs";
import { join } from "path";

/** For the guard tests, which read the source of the screens. */

/** Tests and stories: what a guard of the screens skips. */
export const NOT_ON_SCREEN = /^stories$|\.test\.tsx?$/;

/**
 * Every TypeScript file under `root`, without the files and folders whose name matches `skip`. It
 * throws when there are none, so that a guard whose folder has moved fails rather than passes.
 */
export function sourceFiles(root: string, skip: RegExp): string[] {
  const walk = (dir: string): string[] =>
    readdirSync(dir).flatMap((name) => {
      if (skip.test(name)) return [];
      const path = join(dir, name);
      if (statSync(path).isDirectory()) return walk(path);
      return /\.tsx?$/.test(name) ? [path] : [];
    });
  const files = walk(root);
  if (!files.length) throw new Error(`No source files in ${root}`);
  return files;
}
