import { defineConfig } from "@playwright/test";

// The tests run against a real server (API + built UI): VT_E2E_URL, default the local one.
export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  workers: 1, // the specs share one server and its datasets, and a busy server slows the editor
  use: { baseURL: process.env.VT_E2E_URL ?? "http://127.0.0.1:8123", viewport: { width: 1400, height: 900 } },
  reporter: "list",
});
