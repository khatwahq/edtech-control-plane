/**
 * The production nginx (frontend/nginx/) puts a fresh random nonce into this page's `csp-nonce` meta tag on every
 * response and allows `<style>` elements carrying it (style-src). Radix's scroll lock writes its `<style>` element
 * through react-style-singleton, which tags it with this value (get-nonce reads `__webpack_nonce__`). Imported first in
 * main.tsx, before any component renders. In development the placeholder stays unreplaced and nothing is set (the Vite
 * server sends no CSP). The nonce only allows styles; scripts stay limited to same-origin files.
 */
declare global {
  var __webpack_nonce__: string | undefined;
}

const PLACEHOLDER = "__CSP_NONCE__";
const meta = document.querySelector<HTMLMetaElement>('meta[name="csp-nonce"]');
const nonce = meta?.content ?? "";

if (nonce !== PLACEHOLDER && /^[0-9a-f]{32}$/.test(nonce)) globalThis.__webpack_nonce__ = nonce;
meta?.remove(); // read once; not left in the document



/** The per-response style nonce, for libraries that take it as a prop (Radix Select's viewport `<style>`). */
export function cspNonce(): string | undefined {
  return globalThis.__webpack_nonce__;
}
