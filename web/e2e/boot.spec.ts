import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

/**
 * The first load (Spec 16 section 17.6, D-135): the built page draws its own placeholder, its stylesheet does not hold back
 * the first paint, and it works under the desktop app's content security policy.
 */

const here = dirname(fileURLToPath(import.meta.url));
const TAURI = resolve(here, "../../apps/desktop/src-tauri/tauri.conf.json");

const built = async (request: import("@playwright/test").APIRequestContext) => (await request.get("/")).text();

test("the built index.html has no stylesheet link, no on... attribute and no style attribute", async ({ request }) => {
  const html = await built(request);
  expect(html).not.toMatch(/<link[^>]+rel=["']?stylesheet/i);
  expect(html).toMatch(/<link[^>]+rel="?preload"?[^>]+data-app-css|<link[^>]+data-app-css[^>]+rel="?preload"?/);
  expect(html).not.toMatch(/<[a-z][^>]*\s(on[a-z]+)\s*=/i);
  expect(html).not.toMatch(/<[a-z][^>]*\sstyle\s*=/i);
});

test("with the script held back, the placeholder shows the shell's shape, then the app replaces it", async ({ page }) => {
  let release: () => void = () => undefined;
  const held = new Promise<void>((resolveHold) => (release = resolveHold));
  await page.route(/\/assets\/.*\.js$/, async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/", { waitUntil: "commit" });
  const boot = page.locator("#boot");
  await expect(boot).toBeVisible();
  await expect(boot.locator(".side")).toBeVisible();
  await expect(boot.locator(".top")).toBeVisible();
  await expect(boot.getByRole("status")).toHaveText("Loading");
  await page.screenshot({ path: "test-results/workspace/placeholder.png" });
  release();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await expect(page.locator("#boot")).toHaveCount(0);
});

test("with the script refused, it says the app did not load and offers Reload", async ({ page }) => {
  await page.route(/\/assets\/.*\.js$/, (route) => route.abort());
  await page.goto("/", { waitUntil: "commit" });
  const note = page.getByRole("alert");
  await expect(note).toContainText("The app did not load");
  await expect(note.getByRole("button", { name: "Reload" })).toBeVisible();
  await page.screenshot({ path: "test-results/workspace/not-loaded.png" });
});

test("with the stylesheet refused, it says the app did not load too", async ({ page }) => {
  await page.route(/\/assets\/.*\.css$/, (route) => route.abort());
  await page.goto("/", { waitUntil: "commit" });
  await expect(page.getByRole("alert")).toContainText("The app did not load");
});

test("the page still draws the app under the desktop app's policy, with the hash of each inline script and style", async ({ page, request }) => {
  const config = JSON.parse(readFileSync(TAURI, "utf8")) as { app: { security: { csp: string } } };
  const html = await built(request);
  const hash = (text: string) => `'sha256-${createHash("sha256").update(text).digest("base64")}'`;
  const inline = (tag: string) => [...html.matchAll(new RegExp(`<${tag}(?![^>]*\\ssrc=)[^>]*>([\\s\\S]*?)</${tag}>`, "gi"))].map((found) => hash(found[1]!));
  const policy = config.app.security.csp
    .split(";")
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => {
      const [name, ...sources] = part.split(/\s+/);
      if (name === "script-src") return `${name} ${[...sources, ...inline("script")].join(" ")}`;
      if (name === "style-src") return `${name} ${[...sources.filter((source) => source !== "'unsafe-inline'"), ...inline("style")].join(" ")}`;
      return part;
    })
    .join("; ");
  expect(policy).toContain("sha256-");
  expect(policy).not.toContain("'unsafe-inline'");

  const violations: string[] = [];
  page.on("console", (message) => {
    if (/content security policy/i.test(message.text())) violations.push(message.text());
  });
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (event) => console.error(`Content Security Policy: ${event.violatedDirective} ${event.blockedURI}`));
  });
  await page.route("/", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), "content-security-policy": policy } });
  });
  await page.goto("/");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await expect(page.locator("#boot")).toHaveCount(0);
  expect(violations).toEqual([]);
});

test.describe("an address no screen answers", () => {
  for (const path of ["/no-such-page", "/orders", "/positions", "/logs", "/no-such-page/deeper", "/settings/data"]) {
    test(`${path} shows the not-found screen inside the app, and its link goes home`, async ({ page }) => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
      await expect(page.getByText("There is nothing at this address")).toBeVisible();
      await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
      await expect(page.locator("body")).not.toContainText(/Unexpected Application Error|Hey developer|ErrorBoundary/);
      if (path === "/no-such-page") await page.screenshot({ path: "test-results/workspace/not-found.png" });
      await page.getByRole("link", { name: "Go to Home" }).click();
      await expect(page).toHaveURL(/\/$/);
      await expect(page.getByRole("heading", { level: 1, name: "Home" })).toBeVisible();
    });
  }

  test("speaks Vietnamese when the language is Vietnamese", async ({ page }) => {
    await page.addInitScript(() => localStorage.setItem("vt-locale", "vi"));
    await page.goto("/no-such-page");
    await expect(page.getByRole("heading", { level: 1, name: "Không tìm thấy trang" })).toBeVisible();
    await page.screenshot({ path: "test-results/workspace/not-found-vi.png" });
    await page.getByRole("link", { name: "Về Trang chủ" }).click();
    await expect(page).toHaveURL(/\/$/);
  });

  test("a missing run keeps its own screen", async ({ page }) => {
    await page.goto("/research/runs/no-such-run");
    await expect(page.getByText("Page not found")).toHaveCount(0);
  });
});
