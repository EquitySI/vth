import { expect, test, type Page, type Request } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// The Plugins page on a plain-http address that is not localhost (PLG-54): a LAN name or a reverse proxy in front of
// `vth serve`. The browser resolves the name `vth.test` to 127.0.0.1 (a host-resolver rule) and, as on any plain-http
// origin that is not localhost, sends no Sec-Fetch-* headers there. The server lists the name (--allow-host) and
// serves the catalog of plugin_catalog.py: no network. The page reads the catalog, the offers, the detail and the
// pictures with X-Requested-By, and a read of /api/ without it is still refused 403 CROSS_SITE_REQUEST. The change
// API keeps its own rules: with no Sec-Fetch-Site the review is refused (`bad_fetch_site`) and nothing is applied.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const python = () => [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";
const NAME = "vth.test";

test.use({ launchOptions: { args: [`--host-resolver-rules=MAP ${NAME} 127.0.0.1`] } });

function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
}

let work = "";
let server: ChildProcess | undefined;
let base = "";

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-lan-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const port = await freePort();
  server = spawn(python(), [join(here, "plugin_catalog.py"), work, "serve", String(port), "--allow-host", NAME], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root },
    stdio: "ignore",
  });
  base = `http://${NAME}:${port}`;
  for (let attempt = 0; attempt < 300; attempt += 1) {
    try {
      if ((await fetch(`http://127.0.0.1:${port}/healthz`)).ok) return;
    } catch {
      // not up yet
    }
    await new Promise((wait) => setTimeout(wait, 100));
  }
  throw new Error("the server did not answer /healthz");
});

test.afterAll(async () => {
  if (server && server.exitCode === null) {
    const gone = new Promise((done) => server?.once("exit", done));
    server.kill("SIGTERM");
    await Promise.race([gone, new Promise((wait) => setTimeout(wait, 5_000))]);
    if (server.exitCode === null) server.kill("SIGKILL");
  }
  if (work) rmSync(work, { recursive: true, force: true });
});

interface Seen {
  method: string;
  url: string;
  status: number;
  headers: Record<string, string>;
}

/** Every /api/ request the page sends, with the headers it carried and the status it got. */
function watch(page: Page) {
  const seen: Seen[] = [];
  const pending: Promise<void>[] = [];
  const add = (request: Request) => {
    if (!new URL(request.url()).pathname.startsWith("/api/")) return;
    pending.push(
      (async () => {
        const response = await request.response();
        seen.push({ method: request.method(), url: request.url(), status: response?.status() ?? 0, headers: await request.allHeaders() });
      })(),
    );
  };
  page.on("requestfinished", add);
  return {
    /** The requests so far. The page keeps polling: one that ends later is not read, because the page may be closed by then. */
    all: async () => {
      page.off("requestfinished", add);
      await Promise.all(pending);
      return seen;
    },
  };
}

/** A card of the marketplace (UX-08m: every entry of the catalog is there), by its title. */
const row = (page: Page, title: string) => page.getByRole("article").filter({ has: page.getByRole("heading", { name: title, exact: true }) });

test("the catalog loads on a plain-http name with no Sec-Fetch-* headers: every entry, every picture, no 403", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}/plugins/marketplace`);
  await expect(page.getByRole("heading", { level: 1, name: "Marketplace" })).toBeVisible({ timeout: 30_000 });
  await expect(row(page, "Yahoo chart")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("6 entries", { exact: true })).toBeVisible();
  for (const title of ["Yahoo chart", "DNSE data", "Binance spot", "TWAP orders", "Tight spot", "VN30 daily"]) {
    await expect(row(page, title)).toBeVisible();
  }
  await expect(page.getByText("The marketplace did not load")).toHaveCount(0);
  const images = () =>
    page.locator("img").evaluateAll((all) => all.map((image) => ({ src: image.getAttribute("src") ?? "", loaded: (image as HTMLImageElement).complete && (image as HTMLImageElement).naturalWidth > 0 })));
  await expect.poll(async () => (await images()).filter((one) => one.loaded).length).toBeGreaterThanOrEqual(5);
  for (const one of await images()) expect(one.src.startsWith(`blob:${base}/`)).toBe(true);

  const calls = await seen.all();
  expect(calls.map((call) => new URL(call.url).pathname)).toEqual(expect.arrayContaining(["/api/v1/plugins/catalog", "/api/v1/plugins/changes"]));
  expect(calls.some((call) => new URL(call.url).pathname.startsWith("/api/v1/plugins/assets/"))).toBe(true);
  expect(calls.filter((call) => call.headers["sec-fetch-site"] !== undefined).map((call) => call.url)).toEqual([]);
  const reads = calls.filter((call) => call.method === "GET");
  expect(reads.filter((call) => !/\S/.test(call.headers["x-requested-by"] ?? "")).map((call) => call.url)).toEqual([]);
  expect(calls.filter((call) => call.status !== 200).map((call) => `${call.status} ${call.url}`)).toEqual([]);
  await page.close();
});

test("the server still refuses a read of the catalog without X-Requested-By: 403 CROSS_SITE_REQUEST", async ({ browser }) => {
  const page = await browser.newPage();
  await page.goto(`${base}/plugins`);
  const read = (headers: Record<string, string>) =>
    page.evaluate(async (sent) => {
      const response = await fetch("/api/v1/plugins/catalog?kind=all", { headers: sent });
      const body = (await response.json()) as { error?: { kind?: string; details?: { reason?: string } }; entries?: unknown[] };
      return { status: response.status, kind: body.error?.kind ?? null, reason: body.error?.details?.reason ?? null, entries: body.entries?.length ?? null };
    }, headers);
  expect(await read({})).toEqual({ status: 403, kind: "CROSS_SITE_REQUEST", reason: "no_fetch_metadata", entries: null });
  expect(await read({ "X-Requested-By": "vth-ui" })).toEqual({ status: 200, kind: null, reason: null, entries: 6 });
  await page.close();
});

test("the detail reads its text and pictures, and the install review opens; the change API keeps its own rules", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}/plugins?item=equitysi/yahoo-chart`);
  await expect(page.getByRole("heading", { level: 1, name: "yahoo-chart", exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByLabel("Description", { exact: true })).toContainText("Candles of any Yahoo symbol", { timeout: 30_000 });
  await page.getByRole("button", { name: /^Install\b/ }).first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: /^Install yahoo-chart/ })).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByRole("alert")).toContainText("The review could not be read", { timeout: 30_000 });
  await expect(dialog.getByRole("alert")).toContainText("bad_fetch_site");

  const calls = await seen.all();
  const prepare = calls.find((call) => call.url.endsWith("/api/v1/plugins/changes/prepare"));
  expect(prepare?.status).toBe(403);
  expect(prepare?.headers["x-requested-by"]).toBe("vth-ui");
  expect(calls.some((call) => call.url.endsWith("/api/v1/plugins/changes/apply"))).toBe(false);
  const reads = calls.filter((call) => call.method === "GET");
  expect(reads.filter((call) => !/\S/.test(call.headers["x-requested-by"] ?? "")).map((call) => call.url)).toEqual([]);
  expect(reads.filter((call) => call.status !== 200).map((call) => `${call.status} ${call.url}`)).toEqual([]);
  await page.close();
});
