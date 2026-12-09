import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

const server = process.env.VT_API ?? "http://127.0.0.1:8000";

// The React plugin asks Vite to pre-bundle the JSX runtime. Ours is the app's own source: a pre-bundled copy
// would have a language context of its own, and nothing would be translated in `npm run dev`.
const runtimeAsSource: Plugin = {
  name: "lang-runtime-as-source",
  configResolved(config) {
    for (const { optimizeDeps } of [config, ...Object.values(config.environments)]) {
      optimizeDeps.include = optimizeDeps.include?.filter((id) => !id.startsWith("@lang/"));
    }
  },
};

// The built page's stylesheet does not hold back the first paint: index.html draws its own placeholder, the build makes
// the stylesheet a preload, and src/main.tsx turns it into a stylesheet and draws once it has loaded (src/boot.ts). No
// `onload` attribute does the switch: the desktop app's content security policy (`script-src 'self'`) blocks it.
const stylesAfterFirstPaint: Plugin = {
  name: "styles-after-first-paint",
  apply: "build",
  transformIndexHtml: {
    order: "post",
    handler: (html) =>
      html.replace(/<link rel="stylesheet"( crossorigin)? href="([^"]+)">/g, `<link rel="preload" as="style"$1 href="$2" data-app-css>`),
  },
};

export default defineConfig({
  // The JSX goes through src/i18n, which translates what each element shows from the design's catalogs.
  plugins: [react({ jsxImportSource: "@lang" }), runtimeAsSource, tailwindcss(), stylesAfterFirstPaint],
  resolve: { alias: { "@lang": fileURLToPath(new URL("./src/i18n", import.meta.url)) } },
  // What our runtime wraps is CommonJS, so it is the one pre-bundled.
  optimizeDeps: { include: ["react/jsx-runtime", "react/jsx-dev-runtime"] },
  server: {
    port: 5173,
    proxy: { "/api": server, "/healthz": server, "/docs": server, "/openapi.json": server },
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 6000 },
  test: { environment: "jsdom", globals: true, css: true, setupFiles: ["tests/setup.ts"], exclude: ["e2e/**", "node_modules/**"] },
});
