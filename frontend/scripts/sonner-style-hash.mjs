// The CSP hash of the <style> element sonner inserts when it loads (style-src in frontend/nginx/security-headers.conf).
// sonner's bundle calls __insertCSS("<css>") once; the hash covers that exact string as the browser sees it.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { runInNewContext } from "node:vm";

export function sonnerStyleHash() {
  const require = createRequire(import.meta.url);
  const source = readFileSync(require.resolve("sonner").replace(/index\.js$/, "index.mjs"), "utf8");
  const calls = [...source.matchAll(/__insertCSS\(("(?:[^"\\]|\\.)*")\)/g)];
  if (calls.length !== 1) throw new Error(`expected one __insertCSS("…") call in sonner, found ${calls.length}`);
  const css = runInNewContext(calls[0][1]); // a string literal only: the regex admits nothing else
  return `sha256-${createHash("sha256").update(css, "utf8").digest("base64")}`;
}

if (import.meta.url === `file://${process.argv[1]}`) console.log(sonnerStyleHash());
