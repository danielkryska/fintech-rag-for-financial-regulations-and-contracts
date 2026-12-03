import { rm } from "node:fs/promises";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// MSW is a dev/test-only tool. Vite copies public/ verbatim, so the worker
// script would otherwise ship in the production bundle. Removing it here keeps
// the dev server (which needs public/mockServiceWorker.js) working while
// guaranteeing no service worker reaches dist/.
function removeMockServiceWorker(): Plugin {
  let outDir = "";
  return {
    name: "remove-mock-service-worker",
    apply: "build",
    configResolved(config) {
      outDir = resolve(config.root, config.build.outDir);
    },
    async closeBundle() {
      if (outDir) {
        await rm(resolve(outDir, "mockServiceWorker.js"), { force: true });
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), removeMockServiceWorker()],
  server: {
    port: 5173,
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    restoreMocks: true,
    clearMocks: true,
  },
});
