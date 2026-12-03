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
  },
});
