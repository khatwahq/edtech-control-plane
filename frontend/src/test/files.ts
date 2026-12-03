/// <reference types="node" />
// Test helper: read frontend files from disk (Vitest blanks CSS imports, so ?raw cannot be used for stylesheets).
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";

// npm test runs from the frontend folder (CI: working-directory: frontend).
export const FRONTEND_ROOT = process.cwd();

export function readFrontendFile(path: string): string {
  return readFileSync(join(FRONTEND_ROOT, path), "utf8");
}

/** Every file under src/ with one of the extensions, as [path relative to the frontend root, text]. */
export function readSources(extensions: string[]): [string, string][] {
  const out: [string, string][] = [];
  const walk = (dir: string) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (extensions.some((ext) => entry.name.endsWith(ext))) out.push([relative(FRONTEND_ROOT, full), readFileSync(full, "utf8")]);
    }
  };
  walk(join(FRONTEND_ROOT, "src"));
  return out;
}
