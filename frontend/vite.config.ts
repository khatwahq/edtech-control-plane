/// <reference types="vitest/config" />
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The SPA and /api/ share one origin (no CORS, SECURITY_AND_PERMISSIONS.md §2). In development the Vite server
// proxies /api/ to Django, so the browser still sees a single origin.
const apiTarget = process.env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api/": { target: apiTarget, changeOrigin: false },
      // W-1b: the platform's brand preview is served by Django too (the same origin as the page that frames it)
      "/preview/": { target: apiTarget, changeOrigin: false },
    },
  },
  build: {
    sourcemap: false,
    // Never inline assets as data: URIs: fonts and the logo stay separate same-origin files (the planned CSP).
    assetsInlineLimit: 0,
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    // Radix selects and drawers take several user-event steps; about 1 s each on a quiet machine, but up to 5 s under
    // load. The margin keeps a busy CI runner from failing a correct test on time alone.
    testTimeout: 15_000,
  },
});
