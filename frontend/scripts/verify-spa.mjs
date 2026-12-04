// Checks the SPA's security headers and the built output against them (docs/DEVELOPMENT.md, "SPA image and CSP").
//
//   node scripts/verify-spa.mjs                         static: nginx/security-headers.conf and dist/ (after the build)
//   node scripts/verify-spa.mjs --url http://host:8080/ live: also fetches the served page and an asset from the image
//   node scripts/verify-spa.mjs --url https://cp.example.com/ --edge
//                                                       live through the TLS edge (deploy/edge/Caddyfile): the same
//                                                       checks, except that HSTS must be present (once, no preload)
//
// Exits non-zero on the first list of failures. CI runs both modes in the frontend job.
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { sonnerStyleHash } from "./sonner-style-hash.mjs";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const EMPTY_STYLE_HASH = "sha256-47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=";
const failures = [];
const check = (ok, message) => ok || failures.push(message);

// --- the configured headers ------------------------------------------------------------------------------------------
const conf = readFileSync(join(root, "nginx/security-headers.conf"), "utf8");
const headers = Object.fromEntries(
  [...conf.matchAll(/^add_header\s+(\S+)\s+"([^"]*)"\s+always;$/gm)].map(([, name, value]) => [name.toLowerCase(), value]),
);
const csp = headers["content-security-policy"] ?? "";
const directives = Object.fromEntries(
  csp.split(";").map((part) => part.trim().split(/\s+/)).filter(([name]) => name).map(([name, ...values]) => [name, values]),
);
const expected = {
  "default-src": ["'self'"],
  "script-src": ["'self'"],
  "style-src": ["'self'", "'nonce-$request_id'", `'${sonnerStyleHash()}'`, `'${EMPTY_STYLE_HASH}'`],
  "img-src": ["'self'"],
  "font-src": ["'self'"],
  "connect-src": ["'self'"],
  "object-src": ["'none'"],
  "base-uri": ["'self'"],
  "form-action": ["'self'"],
  "frame-ancestors": ["'none'"],
};
check(JSON.stringify(directives) === JSON.stringify(expected),
  `CSP directives differ from the expected policy (a sonner update changes its hash: ${sonnerStyleHash()}):\n  got      ${JSON.stringify(directives)}\n  expected ${JSON.stringify(expected)}`);
check(!/unsafe-|\*|data:|blob:|http:|https:/.test(csp), "CSP contains an unsafe-*, wildcard, scheme or data:/blob: source");
const fixed = {
  "x-content-type-options": "nosniff",
  "x-frame-options": "DENY",
  "referrer-policy": "same-origin",
  "cross-origin-opener-policy": "same-origin",
  "cross-origin-resource-policy": "same-origin",
};
for (const [name, value] of Object.entries(fixed)) check(headers[name] === value, `${name} is not "${value}"`);
// Every feature Chrome allowed by default on 2026-12-03, plus unload, is denied (a feature left out keeps its default).
const DENIED_FEATURES = [
  "accelerometer",
  "ambient-light-sensor",
  "aria-notify",
  "attribution-reporting",
  "autoplay",
  "bluetooth",
  "browsing-topics",
  "camera",
  "captured-surface-control",
  "ch-device-memory",
  "ch-downlink",
  "ch-dpr",
  "ch-ect",
  "ch-prefers-color-scheme",
  "ch-prefers-reduced-motion",
  "ch-prefers-reduced-transparency",
  "ch-rtt",
  "ch-save-data",
  "ch-ua",
  "ch-ua-arch",
  "ch-ua-bitness",
  "ch-ua-form-factors",
  "ch-ua-full-version",
  "ch-ua-full-version-list",
  "ch-ua-high-entropy-values",
  "ch-ua-mobile",
  "ch-ua-model",
  "ch-ua-platform",
  "ch-ua-platform-version",
  "ch-ua-wow64",
  "ch-viewport-height",
  "ch-viewport-width",
  "ch-width",
  "clipboard-read",
  "clipboard-write",
  "compute-pressure",
  "cross-origin-isolated",
  "deferred-fetch",
  "deferred-fetch-minimal",
  "digital-credentials-create",
  "digital-credentials-get",
  "display-capture",
  "encrypted-media",
  "focus-without-user-activation",
  "fullscreen",
  "gamepad",
  "geolocation",
  "gyroscope",
  "hid",
  "identity-credentials-get",
  "idle-detection",
  "interest-cohort",
  "keyboard-map",
  "language-detector",
  "language-model",
  "local-fonts",
  "local-network",
  "local-network-access",
  "loopback-network",
  "magnetometer",
  "media-playback-while-not-visible",
  "microphone",
  "midi",
  "on-device-speech-recognition",
  "otp-credentials",
  "payment",
  "picture-in-picture",
  "private-state-token-issuance",
  "private-state-token-redemption",
  "publickey-credentials-create",
  "publickey-credentials-get",
  "screen-wake-lock",
  "serial",
  "speaker-selection",
  "storage-access",
  "summarizer",
  "sync-xhr",
  "translator",
  "unload",
  "usb",
  "web-app-installation",
  "web-share",
  "window-management",
  "xr-spatial-tracking",
];
check(headers["permissions-policy"] === DENIED_FEATURES.map((feature) => `${feature}=()`).join(", "),
  "Permissions-Policy does not deny exactly the expected feature list");
fixed["permissions-policy"] = headers["permissions-policy"];
check(!("strict-transport-security" in headers), "HSTS belongs at the TLS edge, not in this image");

// --- the built output ------------------------------------------------------------------------------------------------
const dist = join(root, "dist");
const html = readFileSync(join(dist, "index.html"), "utf8");
check(!/<script(?![^>]*\ssrc=)[^>]*>/i.test(html), "dist/index.html has an inline <script> (script-src 'self' blocks it)");
check(!/\son[a-z]+\s*=/i.test(html), "dist/index.html has an inline event handler attribute");
check(!/\sstyle\s*=/i.test(html) && !/<style/i.test(html), "dist/index.html has inline styles");
check((html.match(/__CSP_NONCE__/g) ?? []).length === 1, "dist/index.html must carry the nonce placeholder exactly once");
for (const file of readdirSync(join(dist, "assets")).filter((name) => name.endsWith(".js"))) {
  const code = readFileSync(join(dist, "assets", file), "utf8");
  check(!/\beval\s*\(|\bnew\s+Function\s*\(|\bFunction\s*\(\s*["'`]/.test(code), `${file} uses eval or new Function (script-src blocks it)`);
  check(!/["'`]data:[a-z]+\/[a-z0-9.+-]+[;,]/i.test(code), `${file} embeds a data: URI (img-src/font-src block it)`);
}

// --- the served page (live mode) -------------------------------------------------------------------------------------
const urlFlag = process.argv.indexOf("--url");
if (urlFlag !== -1) {
  const base = new URL(process.argv[urlFlag + 1] ?? "");
  // The image never sets HSTS; the TLS edge in front of it always does (docs/SECURITY_AND_PERMISSIONS.md §2).
  const edge = process.argv.includes("--edge");
  check(!edge || base.protocol === "https:", "--edge needs an https:// URL");
  const nonces = [];
  for (const path of ["/", "/staff?status=invited"]) {
    const response = await fetch(new URL(path, base), { redirect: "manual" });
    const body = await response.text();
    const nonce = body.match(/name="csp-nonce" content="([^"]*)"/)?.[1] ?? "";
    nonces.push(nonce);
    check(response.status === 200, `${path}: status ${response.status}`);
    check(/^[0-9a-f]{32}$/.test(nonce), `${path}: the nonce placeholder was not replaced`);
    check(response.headers.get("content-security-policy") === csp.replace("$request_id", nonce),
      `${path}: served CSP differs from the configured one with this response's nonce:\n  ${response.headers.get("content-security-policy")}`);
    for (const [name, value] of Object.entries(fixed)) check(response.headers.get(name) === value, `${path}: ${name} not served`);
    check(response.headers.get("cache-control") === "no-store", `${path}: the page must not be cached (its nonce is per response)`);
    const hsts = response.headers.get("strict-transport-security");
    if (edge) {
      check(/^max-age=([3-9][0-9]{2}|[1-9][0-9]{3,})$/.test(hsts ?? ""),
        `${path}: the edge must send exactly one HSTS header, max-age 300 or more, without preload: ${hsts}`);
    } else {
      check(hsts === null, `${path}: HSTS served by the image`);
    }
    const asset = body.match(/src="(\/assets\/[^"]+\.js)"/)?.[1];
    if (path === "/" && asset) {
      const served = await fetch(new URL(asset, base));
      check(served.ok && /immutable/.test(served.headers.get("cache-control") ?? ""), `${asset}: not served as an immutable asset`);
      check(served.headers.get("x-content-type-options") === "nosniff", `${asset}: no nosniff`);
    }
  }
  check(nonces[0] !== nonces[1], "the nonce repeats across responses");
  const missing = await fetch(new URL("/assets/does-not-exist.js", base));
  check(missing.status === 404, "a missing asset must be a 404, not the page");
}

if (failures.length) {
  console.error(`SPA check failed:\n- ${failures.join("\n- ")}`);
  process.exit(1);
}
const mode = urlFlag === -1 ? "static" : process.argv.includes("--edge") ? "static and live through the edge" : "static and live";
console.log(`SPA check passed (${mode}). CSP: ${csp}`);
