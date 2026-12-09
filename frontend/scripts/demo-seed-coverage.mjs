// The browser half of the seed coverage check (docs/DEVELOPMENT.md, "Panel demo seed"). LOCAL ONLY: run it against a
// panel on your own machine after `manage.py seed_panel_demo`, never against the shared host.
//
//   PANEL_COOKIE='__Host-cp_session=...' node scripts/demo-seed-coverage.mjs --base http://localhost:5177
//
// It visits every page and tab of backend/tests/demo_coverage.json (the same map the backend test checks) in a headless
// Chrome, and lists each one that renders an empty state: the panel's EmptyState, a "No ..." text, or a table with no
// row. Exits 1 if it finds any, 2 if it cannot run. PANEL_COOKIE is the cookie header of a signed-in tab of that panel
// (DevTools > Application > Cookies); the script never signs in and sends nothing but page loads and GETs. A session
// is bound to its browser's user agent, so set PANEL_USER_AGENT to that tab's `navigator.userAgent` as well.
//
// No dependency: it drives Chrome over the DevTools protocol with Node's own WebSocket. CHROME_PATH overrides where
// Chrome is found.
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const map = JSON.parse(readFileSync(join(here, "../../backend/tests/demo_coverage.json"), "utf8"));
const argBase = process.argv.indexOf("--base");
const base = (argBase > 0 ? process.argv[argBase + 1] : "http://localhost:5177").replace(/\/$/, "");
const host = new URL(base).hostname;
if (!["localhost", "127.0.0.1", "::1"].includes(host)) {
  console.error(`LOCAL ONLY: ${base} is not this machine. Nothing was opened.`);
  process.exit(2);
}
const cookie = process.env.PANEL_COOKIE ?? "";
if (!cookie) {
  console.error("Set PANEL_COOKIE to the cookie header of a signed-in tab of this panel.");
  process.exit(2);
}
const chromePath = process.env.CHROME_PATH
  ?? (process.platform === "darwin" ? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" : "google-chrome");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const profile = mkdtempSync(join(tmpdir(), "demo-seed-coverage-"));
const chrome = spawn(chromePath, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
  "--window-size=1440,1000", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const endpoint = await new Promise((resolve, reject) => {
  let text = "";
  chrome.stderr.on("data", (chunk) => {
    text += chunk;
    const found = text.match(/DevTools listening on (ws:\/\/\S+)/);
    if (found) resolve(found[1]);
  });
  chrome.on("exit", () => reject(new Error("Chrome exited before it listened")));
  setTimeout(() => reject(new Error("Chrome did not start within 20 s")), 20_000);
});

// --- a minimal DevTools protocol client ------------------------------------------------------------------------------
const socket = new WebSocket(endpoint);
await new Promise((resolve) => socket.addEventListener("open", resolve, { once: true }));
let nextId = 0;
const pending = new Map();
socket.addEventListener("message", ({ data }) => {
  const message = JSON.parse(data);
  if (message.id && pending.has(message.id)) {
    const { resolve, reject } = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(message.error.message));
    else resolve(message.result);
  }
});
const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  const id = ++nextId;
  pending.set(id, { resolve, reject });
  socket.send(JSON.stringify({ id, method, params, sessionId }));
});

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
const page = (method, params) => send(method, params, sessionId);
await page("Network.enable");
if (process.env.PANEL_USER_AGENT) await page("Network.setUserAgentOverride", { userAgent: process.env.PANEL_USER_AGENT });
for (const part of cookie.split(";")) {
  const at = part.indexOf("=");
  if (at < 1) continue;
  const name = part.slice(0, at).trim();
  await page("Network.setCookie", { name, value: part.slice(at + 1).trim(), url: base, path: "/", secure: name.startsWith("__Host-") });
}
const evaluate = async (expression) => {
  const { result, exceptionDetails } = await page("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (exceptionDetails) throw new Error(exceptionDetails.text);
  return result.value;
};
const open = async (path) => {
  await page("Page.navigate", { url: base + path });
  for (let waited = 0; waited < 15_000; waited += 250) {  // until the page has loaded and no skeleton is left
    await sleep(250);
    const busy = await evaluate(`document.readyState !== "complete" || !!document.querySelector('[role="status"][aria-label^="Loading"], .animate-pulse')`);
    if (!busy && waited >= 1000) return;
  }
};

// The empty states of the panel: the EmptyState component (a dashed box with a heading), a "No ... ." sentence outside a
// table (not a value such as an outcome "No reply", nor a table cell "No numbers yet"), an empty table. A route's
// "sweep_allows" in the map lists the texts that page shows by design (each with its reason there).
const EMPTY = `(() => {
  const found = [];
  for (const box of document.querySelectorAll("main div.border-dashed")) {
    const title = box.querySelector("h2");
    if (title) found.push("empty state: " + title.textContent.trim());
  }
  for (const node of document.querySelectorAll("main p, main h2, main h3, main td, main li, main span")) {
    const text = node.textContent.trim();
    if (node.children.length === 0 && /^No [a-z].*[.]$/s.test(text) && !node.closest("table")) found.push("text: " + text.slice(0, 80));
  }
  for (const table of document.querySelectorAll("main table")) {
    const rows = table.tBodies.length ? [...table.tBodies].reduce((sum, body) => sum + body.rows.length, 0) : 0;
    if (rows === 0) found.push("a table with no row");
  }
  if (location.pathname === "/login") found.push("signed out: PANEL_COOKIE is not a live session of this panel");
  return [...new Set(found)];
})()`;

let failed = [];
try {
  await open("/");
  const params = {};
  const fill = (text) => text.replace(/\{(\w+)\}/g, (_, name) => encodeURIComponent(params[name]));
  for (const [name, rule] of Object.entries(map.params)) {
    const value = await evaluate(`fetch(${JSON.stringify("/api/" + fill(rule.from))}, { credentials: "same-origin" })
      .then((r) => r.ok ? r.json() : null)
      .then((body) => { const rows = body && (body.results ?? body); const row = Array.isArray(rows) ? rows[0] : null;
        return row ? ${JSON.stringify(rule.field)}.split(".").reduce((v, k) => v && v[k], row) : null; })`);
    if (value == null) throw new Error(`no row for the page parameter ${name} (${rule.from}): is the demo seeded and the cookie live?`);
    params[name] = String(value);
  }
  const pages = [];
  for (const [route, entry] of Object.entries(map.routes)) {
    const allows = entry.sweep_allows ?? [];
    if (entry.page) pages.push([route, entry.page, allows]);
    for (const [tab, value] of Object.entries(entry.tabs ?? {})) if (value.page) pages.push([`${route} tab ${tab}`, value.page, allows]);
  }
  for (const [label, path, allows] of pages) {
    await open(fill(path));
    const empties = (await evaluate(EMPTY)).filter((what) => !allows.some((text) => what.includes(text)));
    console.log(`${empties.length ? "EMPTY" : "ok   "} ${label} (${fill(path)})${empties.length ? ": " + empties.join("; ") : ""}`);
    if (empties.length) failed.push(label);
  }
} catch (error) {
  console.error(String(error.message ?? error));
  failed = null;
} finally {
  socket.close();
  chrome.kill();
  await sleep(300);
  rmSync(profile, { recursive: true, force: true });
}
if (failed === null) process.exit(2);
console.log(failed.length ? `\n${failed.length} page(s) render an empty state.` : "\nEvery page and tab shows data.");
process.exit(failed.length ? 1 : 0);
