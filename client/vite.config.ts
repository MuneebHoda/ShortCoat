import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { configDefaults, defineConfig } from "vitest/config";

const mediaFixtureWithoutHmr: Plugin = {
  name: "media-fixture-without-hmr",
  apply: "serve",
  transformIndexHtml: {
    order: "post",
    handler(html, context) {
      if (
        ![
          "/tests/browser/harness.html",
          "/tests/browser/interview.html",
          "/tests/browser/report.html",
          "/tests/browser/camera.html",
          "/tests/browser/e2e.html",
        ].includes(context.path)
      )
        return html;
      // Vite injects its WebSocket client even with hmr:false. The synthetic
      // privacy fixture needs no HMR and must reject every application socket.
      return html.replace(
        /<script type="module" src="\/@vite\/client"><\/script>/g,
        "",
      );
    },
  },
};

export default defineConfig(({ mode }) => ({
  plugins: [
    react(),
    ...(mode === "media-test" ? [mediaFixtureWithoutHmr] : []),
  ],
  server: {
    hmr: mode === "media-test" ? false : undefined,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/internal": "http://127.0.0.1:8000",
    },
  },
  test: {
    exclude: [...configDefaults.exclude, "tests/browser/**"],
    environment: "jsdom",
    setupFiles: ["./src/test-setup.ts"],
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.*", "src/test-setup.ts"],
      reporter: ["text", "lcov", "html"],
    },
  },
}));
