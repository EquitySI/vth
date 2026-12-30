import { expect, test, type Browser, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, renameSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// One-click changes of JS plugins on the Plugins page (PLG-15, Spec 41 section 16), on a server of its own whose
// catalog is a git repository on disk (plugin_catalog.py): no network. Each change is read by `prepare`, shown in
// the review, and applied only by the review's own button: install at the latest, install a chosen version, an update
// that asks for more (its own box), a roll back and a remove. Cancel changes nothing. A phone has no install control.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const python = () => [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";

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
  work = mkdtempSync(join(tmpdir(), "vth-plugins-oneclick-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const port = await freePort();
  server = spawn(python(), [join(here, "plugin_catalog.py"), work, "serve", String(port)], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root },
    stdio: "ignore",
  });
  base = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 300; attempt += 1) {
    try {
      if ((await fetch(`${base}/healthz`)).ok) return;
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

/** Every request the page sends: none leaves the origin, and the apply calls are counted. */
function watch(page: Page) {
  const seen: string[] = [];
  page.on("request", (request) => seen.push(`${request.method()} ${request.url()}`));
  return {
    applies: () => seen.filter((line) => line.startsWith("POST ") && line.endsWith("/api/v1/plugins/changes/apply")).length,
    // A picture is drawn from a `blob:` address of this page's own origin: no request leaves it.
    outside: () => seen.filter((line) => !line.split(" ")[1]!.startsWith(base) && !line.split(" ")[1]!.startsWith("data:") && !line.split(" ")[1]!.startsWith(`blob:${base}/`)),
  };
}

async function plugins(browser: Browser) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}/plugins`);
  await expect(page.getByRole("heading", { level: 1, name: "Plugins" })).toBeVisible();
  // The left bar lists the installed plugin by its title too: the catalog is in the page.
  await expect(page.getByRole("main").getByText("Yahoo chart", { exact: true })).toBeVisible({ timeout: 30_000 });
  return { page, seen };
}

const row = (page: Page, title: string) => page.getByRole("row").filter({ has: page.getByText(title, { exact: true }) });

/** The Marketplace: a plugin that is not installed is there, not on the Plugins page (FINAL-7402). */
async function market(browser: Browser) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}/plugins/marketplace`);
  await expect(card(page, "Yahoo chart")).toBeVisible({ timeout: 30_000 });
  return { page, seen };
}

const card = (page: Page, title: string) => page.getByRole("article").filter({ has: page.getByRole("heading", { name: title, exact: true }) });

/** The list of what is installed, in the same tab: the requests of `page` stay counted. */
const toInstalled = (page: Page) => page.goto(`${base}/plugins`);

/** The installed versions in the plugin folder of the fixture: `<owner>/<name>/<version>`. */
function folder(owner: string, name: string): string[] {
  const where = join(work, "plugins-js", owner, name);
  return existsSync(where) ? readdirSync(where).filter((entry) => /^\d/.test(entry)).sort() : [];
}

async function confirm(page: Page, main: RegExp, done: string) {
  const dialog = page.getByRole("dialog");
  const button = dialog.getByRole("button", { name: main });
  await expect(button).toBeEnabled();
  await button.click();
  await expect(dialog.getByText(done, { exact: true })).toBeVisible({ timeout: 30_000 });
  // The job as every install in place shows it: the bar at 100 and its log.
  await expect(dialog.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  await expect(dialog.getByRole("log")).toBeVisible();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
}

test("install at the latest: the review shows the hosts, what it sends and the commit, and only its button applies", async ({ browser }) => {
  // Nothing is installed yet, so the plain address opens the marketplace.
  const first = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await first.goto(`${base}/plugins`);
  await expect(first).toHaveURL(/\/plugins\/marketplace$/, { timeout: 30_000 });
  await first.close();
  const { page, seen } = await market(browser);
  // Where the plugins come from, and when the catalog was checked.
  await expect(page.getByText(/^Checked (just now|\d+ (min|h|days) ago) from$/)).toBeVisible();
  await expect(page.getByText("https://github.com/test/community", { exact: true }).first()).toBeVisible();
  // The server gives the hash of the index file and no commit, so none is named.
  await expect(page.getByText("at commit", { exact: true })).toHaveCount(0);
  await card(page, "Yahoo chart").getByRole("button", { name: "Install yahoo-chart" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Install yahoo-chart 1.1.0" })).toBeVisible();
  await expect(dialog.getByText("Official - EquitySI").first()).toBeVisible();
  await expect(dialog.getByText("stream.example.com")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText("The symbols you chart, to the stream.")).toBeVisible();
  await expect(dialog.getByText(/^[0-9a-f]{40}$/)).toBeVisible();
  await expect(dialog.getByText(/^This review is good for \d:\d\d$/)).toBeVisible();
  expect(seen.applies()).toBe(0);
  await confirm(page, /^Install yahoo-chart 1\.1\.0 \([0-9a-f]{7}\)$/, "Installed yahoo-chart 1.1.0");
  expect(seen.applies()).toBe(1);
  await toInstalled(page);
  await expect(row(page, "Yahoo chart").getByText("Up to date")).toBeVisible({ timeout: 30_000 });
  expect(folder("equitysi", "yahoo-chart")).toEqual(["1.1.0"]);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

// The review Install again opens is tested in plugins-leftovers.test.tsx: this spec already spends the six prepares a
// minute the server allows.
test("a JS plugin that does not load reads Does not load, with Install again", async ({ browser }) => {
  const manifest = join(work, "plugins-js", "equitysi", "yahoo-chart", "1.1.0", "vth-plugin.json");
  renameSync(manifest, `${manifest}.away`);
  try {
    const { page, seen } = await plugins(browser);
    await expect(row(page, "Yahoo chart").getByText("Does not load")).toBeVisible({ timeout: 30_000 });
    await expect(row(page, "Yahoo chart").getByText("Up to date")).toHaveCount(0);
    await expect(row(page, "Yahoo chart").getByRole("button", { name: "Install again yahoo-chart" })).toBeEnabled();
    expect(seen.applies()).toBe(0);
    await page.close();
  } finally {
    renameSync(`${manifest}.away`, manifest);
  }
});

test("Cancel changes nothing", async ({ browser }) => {
  const { page, seen } = await market(browser);
  await card(page, "DNSE data").getByRole("button", { name: "Install kimnt93/dnse-data" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/^[0-9a-f]{40}$/)).toBeVisible({ timeout: 30_000 });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(/\/plugins\/marketplace$/);
  expect(seen.applies()).toBe(0);
  expect(folder("kimnt93", "dnse-data")).toEqual([]);
  await page.reload();
  await expect(card(page, "DNSE data").getByText("Not installed").first()).toBeVisible({ timeout: 30_000 });
  await page.close();
});

test("install another plugin at a chosen version", async ({ browser }) => {
  const { page, seen } = await market(browser);
  await card(page, "DNSE data").getByRole("button", { name: "Version of kimnt93/dnse-data" }).click();
  await page.getByRole("menuitem", { name: /^1\.1\.0/ }).click();
  await confirm(page, /^Install kimnt93\/dnse-data 1\.1\.0 \([0-9a-f]{7}\)$/, "Installed kimnt93/dnse-data 1.1.0");
  expect(seen.applies()).toBe(1);
  expect(folder("kimnt93", "dnse-data")).toEqual(["1.1.0"]);
  await toInstalled(page);
  await expect(row(page, "DNSE data").getByRole("button", { name: "Update to 1.2.0 kimnt93/dnse-data" })).toBeVisible({ timeout: 30_000 });
  await page.close();
});

test("an update that asks for more needs its own box", async ({ browser }) => {
  const { page, seen } = await plugins(browser);
  await row(page, "DNSE data").getByRole("button", { name: "Update to 1.2.0 kimnt93/dnse-data" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Widened: this update asks for more")).toBeVisible({ timeout: 30_000 });
  await expect(dialog.getByText("api.dnse.com.vn").first()).toBeVisible();
  const main = dialog.getByRole("button", { name: /^Update kimnt93\/dnse-data to 1\.2\.0 \(/ });
  await expect(main).toBeDisabled();
  await dialog.getByRole("checkbox", { name: "I accept the added permissions and hosts" }).check();
  await confirm(page, /^Update kimnt93\/dnse-data to 1\.2\.0 \(/, "Updated kimnt93/dnse-data to 1.2.0");
  expect(seen.applies()).toBe(1);
  await expect(row(page, "DNSE data").getByText("Up to date")).toBeVisible({ timeout: 30_000 });
  await page.close();
});

test("roll back to the version in the plugin folder, with no download", async ({ browser }) => {
  const { page } = await plugins(browser);
  await row(page, "DNSE data").getByRole("button", { name: "Version of kimnt93/dnse-data" }).click();
  await page.getByRole("menuitem", { name: /^1\.1\.0/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/^No download: this version is in the plugin folder already/)).toBeVisible({ timeout: 30_000 });
  await confirm(page, /^Roll back kimnt93\/dnse-data to 1\.1\.0/, "Now using kimnt93/dnse-data 1.1.0");
  await expect(row(page, "DNSE data").getByRole("button", { name: "Update to 1.2.0 kimnt93/dnse-data" })).toBeVisible({ timeout: 30_000 });
  await page.close();
});

test("remove", async ({ browser }) => {
  const { page } = await plugins(browser);
  await row(page, "DNSE data").getByRole("button", { name: "More for kimnt93/dnse-data" }).click();
  await page.getByRole("menuitem", { name: /^Remove/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("What stops working")).toBeVisible({ timeout: 30_000 });
  // The tab is named as the left bar names it (FINAL-6707).
  await expect(dialog.getByText("Its tab DNSE data in the left bar", { exact: true })).toBeVisible();
  await page.screenshot({ path: "test-results/plugins-6707/stops-page-en.png" });
  await confirm(page, /^Remove kimnt93\/dnse-data$/, "Removed kimnt93/dnse-data");
  await expect(row(page, "DNSE data")).toHaveCount(0, { timeout: 30_000 });
  expect(folder("kimnt93", "dnse-data")).toEqual([]);
  await page.goto(`${base}/plugins/marketplace`);
  await expect(card(page, "DNSE data").getByRole("button", { name: "Install kimnt93/dnse-data" })).toBeVisible({ timeout: 30_000 });
  await page.close();
});

for (const [device, width, height, touch] of [
  ["phone", 390, 844, false],
  ["tablet", 820, 1180, false],
  ["touch phone", 390, 844, true],
  ["touch tablet", 820, 1180, true],
  ["touch tablet", 1024, 1366, true],
  ["touch tablet in landscape", 1366, 1024, true],
] as const) {
  test(`a ${device} (${width} px) has no install control`, async ({ browser }) => {
    const page = await browser.newPage({ viewport: { width, height }, hasTouch: touch });
    const seen = watch(page);
    await page.goto(`${base}/plugins?change=install:equitysi/yahoo-chart@1.0.0`);
    // Below 1 024 px the web is the app, where every other address lands on Chat (SH-14); from it, Home.
    const app = width < 1024;
    await expect(page).toHaveURL(new RegExp(`^${base}/${app ? "chat" : ""}$`));
    await expect(page.locator(app ? "[data-platform='app']" : "main[data-platform]").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /^(Install|Update|Version of|Remove)/ })).toHaveCount(0);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(seen.applies()).toBe(0);
    expect(folder("equitysi", "yahoo-chart")).toEqual(["1.1.0"]);
    await page.close();
  });
}

// The catalog of this server lists none of the starter plugins, so the page says so and opens no review.
test("the starter groups are one button, and a plugin the catalog does not list is not an error", async ({ browser }) => {
  const { page, seen } = await plugins(browser);
  await page.getByRole("button", { name: "Starter plugins" }).click();
  await page.getByRole("menuitem", { name: "Order execution" }).click();
  await expect(page.getByText("Its other plugins are not in the catalog yet.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(seen.applies()).toBe(0);
  await page.close();
});

test("a PC with a mouse at 1024 px keeps the install control", async ({ browser }) => {
  const page = await browser.newPage({ viewport: { width: 1024, height: 768 } });
  await page.goto(`${base}/plugins/marketplace`);
  await expect(card(page, "DNSE data").getByRole("button", { name: "Install kimnt93/dnse-data" })).toBeVisible({ timeout: 30_000 });
  await page.close();
});
