import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const server = process.env.VT_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { "/api": server, "/healthz": server, "/docs": server, "/openapi.json": server },
  },
  build: { outDir: "dist", chunkSizeWarningLimit: 6000 },
  test: { environment: "jsdom", globals: true, setupFiles: ["tests/setup.ts"], exclude: ["e2e/**", "node_modules/**"] },
});
