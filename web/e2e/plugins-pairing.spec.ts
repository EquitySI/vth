import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Pairing the Plugins page (PLG-45, docs/api/plugins-changes.md "Pairing the page"), on a server of its own that can
// pair (plugin_catalog.py serve-paired): its terminal is a file, where the spec reads the code as a person reads it.
// A Python package, a profile and a dataset are installed by click, each through the same review modal, after the page
// was paired with the code; then each is removed. The package is built by pip from its source and installed into the
// fixture's own Python environment. First, a second server reads the same entries from a catalog index of version 2:
// the page shows the same cards with the same kinds. No network.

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

/** `plugin_catalog.py <folder> <mode> <port>` on a free port, once it answers `/healthz`. */
async function start(folder: string, mode: "serve" | "serve-paired", env: Record<string, string> = {}): Promise<{ child: ChildProcess; at: string }> {
  const port = await freePort();
  const child = spawn(python(), [join(here, "plugin_catalog.py"), folder, mode, String(port)], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root, ...env },
    stdio: "ignore",
  });
  const at = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 600; attempt += 1) {
    try {
      if ((await fetch(`${at}/healthz`)).ok) return { child, at };
    } catch {
      // not up yet
    }
    await new Promise((wait) => setTimeout(wait, 100));
  }
  throw new Error("the server did not answer /healthz");
}

async function stop(child: ChildProcess | undefined) {
  if (child && child.exitCode === null) {
    const gone = new Promise((done) => child.once("exit", done));
    child.kill("SIGTERM");
    await Promise.race([gone, new Promise((wait) => setTimeout(wait, 5_000))]);
    if (child.exitCode === null) child.kill("SIGKILL");
  }
}

test.beforeAll(async () => {
  test.setTimeout(180_000);
  work = mkdtempSync(join(tmpdir(), "vth-plugins-pairing-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const started = await start(work, "serve-paired");
  server = started.child;
  base = started.at;
});

test.afterAll(async () => {
  await stop(server);
  if (work) rmSync(work, { recursive: true, force: true });
});

/** Every request the page sends: none leaves the origin. */
function watch(page: Page) {
  const seen: string[] = [];
  page.on("request", (request) => seen.push(`${request.method()} ${request.url()}`));
  return {
    pairs: () => seen.filter((line) => line === `POST ${base}/api/v1/plugins/session/pair`).length,
    // A picture is drawn from a `blob:` address of this page's own origin: no request leaves it.
    outside: () => seen.filter((line) => !line.split(" ")[1]!.startsWith(base) && !line.split(" ")[1]!.startsWith("data:") && !line.split(" ")[1]!.startsWith(`blob:${base}/`)),
  };
}

/** The marketplace with the kinds asked for (UX-08m: packages, profiles and datasets are there, not on /plugins). */
async function plugins(browser: Browser, kinds: string) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}/plugins/marketplace?kind=${kinds}`);
  await expect(page.getByRole("heading", { level: 1, name: "Marketplace" })).toBeVisible();
  return { page, seen };
}

const row = (page: Page, title: string) => page.getByRole("article").filter({ has: page.getByRole("heading", { name: title, exact: true }) });

/** Remove from the entry's detail (the marketplace card has no Remove), then back to the cards. */
async function remove(page: Page, dialog: Locator, title: string, id: string, done: string) {
  await row(page, title).getByRole("link", { name: title, exact: true }).click();
  await page.getByRole("button", { name: `Remove ${id}`, exact: true }).click();
  await expect(dialog.getByText("What stops working")).toBeVisible({ timeout: 60_000 });
  await confirm(dialog, new RegExp(`^Remove ${id.replace(/[/.]/g, "\\$&")}$`), done);
  await page.getByRole("button", { name: "Marketplace", exact: true }).first().click();
  await expect(page.getByRole("heading", { level: 1, name: "Marketplace" })).toBeVisible();
}

/** The codes the server of `folder` wrote on its terminal, oldest first, as `7KQ2-M9XD`. */
function codes(folder = work): string[] {
  const screen = join(folder, "terminal.txt");
  const text = existsSync(screen) ? readFileSync(screen, "utf8") : "";
  return [...text.matchAll(/type this code there: ([0-9A-Z]{4}-[0-9A-Z]{4})/g)].map((found) => found[1]!);
}

/** Read the new code off the terminal, as a person does, and type it into the box. */
async function pair(dialog: Locator, before: number, folder = work): Promise<string> {
  await expect(dialog.getByText("A code appears in the terminal where vth serve runs. Type it here.")).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => codes(folder).length, { timeout: 10_000 }).toBeGreaterThan(before);
  const code = codes(folder).at(-1)!;
  const field = dialog.getByRole("textbox", { name: "Code from the terminal" });
  await field.fill(code.toLowerCase());
  await dialog.getByRole("button", { name: "Pair this page" }).click();
  return code;
}

async function confirm(dialog: Locator, main: RegExp, done: string) {
  const button = dialog.getByRole("button", { name: main });
  await expect(button).toBeEnabled({ timeout: 60_000 });
  await button.click();
  await expect(dialog.getByText(done, { exact: true })).toBeVisible({ timeout: 180_000 });
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
}

/** The import tree of the package in the fixture's own Python environment. */
function installedTwap(): boolean {
  const lib = join(work, "venv", "lib");
  return existsSync(lib) && readdirSync(lib).some((python) => existsSync(join(lib, python, "site-packages", "vth", "community_kimnt93", "twap", "__init__.py")));
}

/** What a page keeps in the browser's storage. */
const kept = (page: Page) => page.evaluate(() => `${JSON.stringify({ ...localStorage })} ${JSON.stringify({ ...sessionStorage })}`.toUpperCase());

/** What the page shows of each card of the marketplace: its title and its kind's word, in the page's order. */
async function cards(page: Page): Promise<string[]> {
  await expect(page.getByRole("article").first()).toBeVisible({ timeout: 30_000 });
  return page.getByRole("article").evaluateAll((articles) =>
    articles.map((article) => `${article.querySelector("h2, h3")?.textContent ?? ""} | ${article.querySelector("[data-kind]")?.textContent ?? ""}`),
  );
}

/** The fields of a listing entry both catalog versions must give alike (the folders and the revision differ). */
type Entry = { id: string; title: string; kind: string; plugin_kind: string; latest: string; summary: string; tags: string[]; versions: { version: string; yanked: boolean }[] };
const fields = ({ id, title, kind, plugin_kind, latest, summary, tags, versions }: Entry): Entry => ({
  id,
  title,
  kind,
  plugin_kind,
  latest,
  summary,
  tags,
  versions: versions.map(({ version, yanked }) => ({ version, yanked })),
});

test("a catalog index of version 2 and one of version 1 with the same entries show the same marketplace", async ({ browser }) => {
  test.setTimeout(240_000);
  const other = mkdtempSync(join(tmpdir(), "vth-plugins-v2-"));
  const v2 = await start(other, "serve", { VTH_E2E_CATALOG: "v2" });
  try {
    const read = async (at: string) => ((await (await fetch(`${at}/api/v1/plugins/catalog?kind=all`, { headers: { "X-Requested-By": "vth-ui" } })).json()) as { entries: Entry[] }).entries.map(fields);
    const [one, two] = [await read(base), await read(v2.at)];
    expect(one.map((entry) => entry.id).sort()).toEqual(["equitysi/binance-spot", "equitysi/yahoo-chart", "kimnt93.twap", "kimnt93/dnse-data", "kimnt93/tight-spot", "kimnt93/vn30"]);
    expect(two).toEqual(one);
    expect(new Set(two.map((entry) => entry.plugin_kind))).toEqual(new Set(["page", "execution", "profile", "dataset"]));
    const shown: string[][] = [];
    for (const at of [base, v2.at]) {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${at}/plugins/marketplace`);
      await expect(page.getByRole("heading", { level: 1, name: "Marketplace" })).toBeVisible();
      const kinds = page.getByRole("group", { name: "Kind" }).getByRole("button");
      await expect(kinds).not.toHaveCount(0); // the heading is there before the catalog
      expect((await kinds.allTextContents()).map((word) => word.replace(/\d+$/, ""))).toEqual(["Market profile", "Connector", "Dataset", "Execution algorithm", "Chat harness", "Page"]);
      shown.push(await cards(page));
      await page.close();
    }
    expect(shown[0]!.length).toBe(6);
    expect(shown[1]).toEqual(shown[0]);
    expect(shown[0]!.map((card) => card.split(" | ")[1])).toEqual(expect.arrayContaining(["Page", "Execution algorithm", "Market profile", "Dataset"]));
  } finally {
    await stop(v2.child);
    rmSync(other, { recursive: true, force: true });
  }
});

test("a package: pair with the terminal's code, install by click through the review, then remove", async ({ browser }) => {
  test.setTimeout(420_000);
  const { page, seen } = await plugins(browser, "connector,dataset,execution");
  await expect(page.getByText("Packages, profiles and datasets ask for a code first")).toBeVisible({ timeout: 30_000 });
  await row(page, "TWAP orders").getByRole("button", { name: "Install kimnt93/twap" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Install kimnt93/twap 1.0.0" })).toBeVisible();

  // A wrong code first: refused, the field emptied, the tries counted.
  await expect(dialog.getByText("A code appears in the terminal where vth serve runs. Type it here.")).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => codes().length, { timeout: 10_000 }).toBe(1);
  const wrong = codes()[0] === "0000-0000" ? "1111-1111" : "0000-0000";
  await dialog.getByRole("textbox", { name: "Code from the terminal" }).fill(wrong);
  await dialog.getByRole("button", { name: "Pair this page" }).click();
  await expect(dialog.getByText("That is not the code the terminal shows. 4 tries left.")).toBeVisible();
  await expect(dialog.getByRole("textbox", { name: "Code from the terminal" })).toHaveValue("");

  // The right one: the same modal goes on to the review.
  await dialog.getByRole("textbox", { name: "Code from the terminal" }).fill(codes()[0]!.toLowerCase());
  await dialog.getByRole("button", { name: "Pair this page" }).click();
  const code = codes()[0]!;
  await expect(dialog.getByText("This runs code on this computer with your rights")).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText(/^Paired with the terminal: the pairing ends in 1[45]:\d\d$/)).toBeVisible();
  await expect(dialog.getByRole("textbox")).toHaveCount(0);
  expect(await kept(page)).not.toContain(code.replace("-", ""));
  expect(await kept(page)).not.toContain(code);
  expect(page.url().toUpperCase()).not.toContain(code.replace("-", ""));
  await dialog.getByRole("checkbox", { name: "I understand this package runs code on this computer with my rights" }).check();
  await confirm(dialog, /^Install kimnt93\/twap 1\.0\.0 \([0-9a-f]{7}\)$/, "Installed kimnt93/twap 1.0.0");
  expect(installedTwap()).toBe(true);
  await expect(page.getByText("This page is paired with the terminal")).toBeVisible();
  await expect(row(page, "TWAP orders").getByText("Installed 1.0.0")).toBeVisible({ timeout: 30_000 });

  // Paired for 15 minutes: the remove asks for no code.
  await remove(page, dialog, "TWAP orders", "kimnt93/twap", "Removed kimnt93/twap");
  await expect(row(page, "TWAP orders").getByRole("button", { name: "Install kimnt93/twap" })).toBeVisible({ timeout: 30_000 });
  expect(installedTwap()).toBe(false);
  expect(seen.pairs()).toBe(1);
  expect(codes()).toHaveLength(1);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("a profile and a dataset: one pairing, install each by click through the review, then remove", async ({ browser }) => {
  test.setTimeout(300_000);
  // A new browser has no paired cookie: it pairs again.
  const { page, seen } = await plugins(browser, "profile,dataset");
  const dialog = page.getByRole("dialog");
  // Counted before the click: the page asks for the code at once, and it can be on the terminal before the click ends.
  const before = codes().length;
  await row(page, "Tight spot").getByRole("button", { name: "Install kimnt93/tight-spot" }).click();
  const code = await pair(dialog, before);
  await expect(dialog.getByText("What it changes")).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("Market profile", { exact: true })).toBeVisible();
  await expect(dialog.getByText("tight_spot", { exact: true })).toBeVisible();
  // Where the file goes and what it holds, before anything is written: the install writes those bytes.
  const file = join(work, "home", "profiles", "tight_spot.yaml");
  await expect(dialog.getByText("No code runs", { exact: true })).toBeVisible();
  await expect(dialog.getByText(file, { exact: true })).toBeVisible();
  const reviewed = `${await dialog.getByLabel("tight_spot.yaml", { exact: true }).innerText()}\n`;
  expect(reviewed).toMatch(/^# installed from kimnt93\/tight-spot 1\.0\.0 [0-9a-f]{40}\nmarket_id: tight_spot\n/);
  expect(existsSync(file)).toBe(false);
  await confirm(dialog, /^Install kimnt93\/tight-spot 1\.0\.0 \([0-9a-f]{7}\)$/, "Installed kimnt93/tight-spot 1.0.0");
  await expect(row(page, "Tight spot").getByText("Installed 1.0.0")).toBeVisible({ timeout: 30_000 });
  expect(readFileSync(file, "utf8")).toBe(reviewed);

  await row(page, "VN30 daily").getByRole("button", { name: "Install kimnt93/vn30" }).click();
  await expect(dialog.getByText("vendor.example").first()).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("The symbols, the interval and the date range.")).toBeVisible();
  const recipe = dialog.getByRole("table", { name: "Recipe of kimnt93/vn30" });
  await expect(recipe.getByRole("row")).toHaveCount(4);
  await expect(recipe.getByText("AAA, BBB")).toBeVisible();
  await expect(dialog.getByText("3 of 4 requests", { exact: true })).toBeVisible();
  await expect(dialog.getByText("The group VN30 is counted when it runs, 200 symbols at most")).toBeVisible();
  await expect(dialog.getByText("Past bars, once: a recipe never starts a live feed.")).toBeVisible();
  // While it downloads: which request runs, its symbol, and the rows so far; then what the dataset holds (FINAL-6706).
  await dialog.getByRole("button", { name: /^Download kimnt93\/vn30 1\.0\.0 \([0-9a-f]{7}\)$/ }).click();
  await expect(dialog.getByText(/^Request [2-4] of 4$/)).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText(/^\d\d,\d{3} rows so far$/)).toBeVisible();
  await expect(dialog.getByText("Downloaded kimnt93/vn30 1.0.0", { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("36,150 rows for 3 symbols. They are in your datasets.")).toBeVisible();
  await expect(dialog.getByText("1 symbol had no data for this period.")).toBeVisible();
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row(page, "VN30 daily").getByText("Installed 1.0.0")).toBeVisible({ timeout: 30_000 });

  await remove(page, dialog, "VN30 daily", "kimnt93/vn30", "Removed kimnt93/vn30");
  await expect(row(page, "VN30 daily").getByRole("button", { name: "Install kimnt93/vn30" })).toBeVisible({ timeout: 30_000 });

  await remove(page, dialog, "Tight spot", "kimnt93/tight-spot", "Removed kimnt93/tight-spot");
  await expect(row(page, "Tight spot").getByRole("button", { name: "Install kimnt93/tight-spot" })).toBeVisible({ timeout: 30_000 });

  expect(seen.pairs()).toBe(1);
  expect(await kept(page)).not.toContain(code.replace("-", ""));
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("Cancel in the pairing box changes nothing, and the code it asked for is not kept", async ({ browser }) => {
  const { page } = await plugins(browser, "dataset");
  const dialog = page.getByRole("dialog");
  const before = codes().length;
  await row(page, "VN30 daily").getByRole("button", { name: "Install kimnt93/vn30" }).click();
  await expect(dialog.getByText("A code appears in the terminal where vth serve runs. Type it here.")).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => codes().length, { timeout: 10_000 }).toBe(before + 1);
  await dialog.getByRole("textbox", { name: "Code from the terminal" }).fill(codes().at(-1)!.slice(0, 4));
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(/\/plugins\/marketplace\?kind=dataset$/);
  await expect(row(page, "VN30 daily").getByRole("button", { name: "Install kimnt93/vn30" })).toBeVisible();
  expect(await kept(page)).not.toContain(codes().at(-1)!.slice(0, 4));
  await page.close();
});

// ---- FINAL-7402: the page of what is installed, an update, a way back and a withdrawn plugin, in both languages ----

const SHOTS = "test-results/plugins-7402";

/** The page as it stands in English, then read again in Vietnamese, where it stays. */
async function shoot(page: Page, name: string, ready: { en: string; vi: string }) {
  for (const locale of ["en", "vi"] as const) {
    if (locale === "vi") await speak(page, locale);
    await expect(page.getByText(ready[locale], { exact: true }).first()).toBeVisible({ timeout: 60_000 });
    await page.screenshot({ path: `${SHOTS}/${name}-${locale}.png` });
  }
}

async function speak(page: Page, locale: "en" | "vi") {
  await page.evaluate((value) => localStorage.setItem("vt-locale", value), locale);
  await page.reload();
}

/** `vth plugins …` as typed on the terminal of the server of `folder`, in the Python environment it runs in. */
function vth(folder: string, ...args: string[]): Record<string, unknown> {
  const ran = spawnSync(join(folder, "venv", "bin", "python3"), [join(here, "plugin_catalog.py"), folder, "cli", "plugins", ...args, "--json"], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root, VTH_E2E_RELEASES: "1" },
    encoding: "utf8",
    timeout: 120_000,
  });
  const line = ran.stdout.split("\n").find((text) => text.startsWith("{"));
  const answer = JSON.parse(line ?? "{}") as { ok?: boolean; data?: Record<string, unknown> };
  expect(answer.ok, ran.stderr).toBe(true);
  return answer.data ?? {};
}

/** The review's one checkbox, its main button and the end of the job, in Vietnamese. */
async function apply(dialog: Locator, main: RegExp, done: string) {
  await dialog.getByRole("checkbox", { name: "Tôi hiểu gói này chạy mã trên máy tính này với quyền của tôi" }).check();
  await dialog.getByRole("button", { name: main }).click();
  await expect(dialog.getByText(done, { exact: true })).toBeVisible({ timeout: 90_000 });
  await dialog.getByRole("button", { name: "Xong" }).click();
  await expect(dialog).toHaveCount(0);
}

test("the review of a profile and of a dataset, in both languages", async ({ browser }) => {
  test.setTimeout(180_000);
  // A server of its own: one pairing and one review a language, under the limits of a minute.
  const folder = mkdtempSync(join(tmpdir(), "vth-plugins-reviews-"));
  const own = await start(folder, "serve-paired");
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const dialog = page.getByRole("dialog");
    const open = (id: string) => page.goto(`${own.at}/plugins/marketplace?change=install:${id}@1.0.0`);
    const shot = async (name: string, locale: string, words: string) => {
      const heading = dialog.getByRole("heading", { name: words, exact: true });
      await expect(heading).toBeVisible({ timeout: 60_000 });
      await heading.scrollIntoViewIfNeeded();
      await page.screenshot({ path: `test-results/plugins-6705/review-${name}-${locale}.png` });
    };
    await open("kimnt93/tight-spot");
    await pair(dialog, 0, folder);
    await shot("profile", "en", "The file");
    // The file is read as lines, as wide as the dialog.
    expect((await dialog.getByLabel("tight_spot.yaml", { exact: true }).boundingBox())!.width).toBeGreaterThan(400);
    await speak(page, "vi");
    await shot("profile", "vi", "Tệp");
    await open("kimnt93/vn30");
    await shot("dataset", "vi", "Công thức");
    await speak(page, "en");
    await shot("dataset", "en", "The recipe");
    await page.close();
  } finally {
    await stop(own.child);
    rmSync(folder, { recursive: true, force: true });
  }
});

for (const words of [
  { locale: "en", box: "Code from the terminal", pair: "Pair this page", main: /^Download kimnt93/, running: /^Request [2-4] of 4$/, ended: "36,150 rows for 3 symbols. They are in your datasets.", stops: "The dataset vn30 and its bars: a backtest that reads it no longer runs" },
  { locale: "vi", box: "Mã từ terminal", pair: "Ghép nối trang này", main: /^Tải (xuống )?kimnt93/, running: /^Yêu cầu [2-4]\/4$/, ended: "36,150 dòng cho 3 mã. Chúng có trong Dataset của bạn.", stops: "Dataset vn30 và các bar của nó: backtest đọc nó sẽ không chạy được nữa" },
] as const) {
  test(`a dataset downloads, as the dialog shows it (${words.locale})`, async ({ browser }) => {
    test.setTimeout(120_000);
    const folder = mkdtempSync(join(tmpdir(), "vth-plugins-download-"));
    const own = await start(folder, "serve-paired");
    try {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.addInitScript((value) => localStorage.setItem("vt-locale", value), words.locale);
      const dialog = page.getByRole("dialog");
      await page.goto(`${own.at}/plugins/marketplace?change=install:kimnt93/vn30@1.0.0`);
      await expect.poll(() => codes(folder).length, { timeout: 30_000 }).toBe(1);
      await dialog.getByRole("textbox", { name: words.box }).fill(codes(folder)[0]!);
      await dialog.getByRole("button", { name: words.pair }).click();
      await dialog.getByRole("button", { name: words.main }).click({ timeout: 60_000 });
      await expect(dialog.getByText(words.running)).toBeVisible({ timeout: 60_000 });
      await page.screenshot({ path: `test-results/plugins-6706/download-running-${words.locale}.png` });
      await expect(dialog.getByText(words.ended, { exact: true })).toBeVisible({ timeout: 60_000 });
      await page.screenshot({ path: `test-results/plugins-6706/download-ended-${words.locale}.png` });
      // Its removal names the dataset (FINAL-6707).
      await page.goto(`${own.at}/plugins?change=remove:kimnt93/vn30`);
      await expect(dialog.getByText(words.stops, { exact: true })).toBeVisible({ timeout: 60_000 });
      await page.screenshot({ path: `test-results/plugins-6707/stops-dataset-${words.locale}.png` });
      await page.close();
    } finally {
      await stop(own.child);
      rmSync(folder, { recursive: true, force: true });
    }
  });
}

test("the page lists what is installed, and a package is updated and rolled back there with no box for what is not new", async ({ browser }) => {
  test.setTimeout(480_000);
  const folder = mkdtempSync(join(tmpdir(), "vth-plugins-releases-"));
  const own = await start(folder, "serve-paired", { VTH_E2E_RELEASES: "1" });
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    const dialog = page.getByRole("dialog");
    const twap = page.getByRole("row").filter({ has: page.getByText("TWAP orders", { exact: true }) });
    const needs = "It names no host. The list is the author's statement; vth does not enforce it.";
    const warns = { en: "This runs code on this computer with your rights", vi: "Việc này chạy mã trên máy tính này với quyền của bạn" };

    // A page and a profile come from the terminal, and an older version of a package from the Marketplace's menu.
    for (const id of ["equitysi/yahoo-chart", "kimnt93/tight-spot"]) vth(folder, "install", id);
    await page.goto(`${own.at}/plugins/marketplace?kind=execution`);
    // A withdrawn plugin says so before a person presses Install.
    await expect(row(page, "Old split orders").getByText("Withdrawn", { exact: true })).toBeVisible({ timeout: 30_000 });
    await expect(row(page, "Old split orders").getByRole("button", { name: "Install a withdrawn version kimnt93/old-split" })).toBeVisible();
    await shoot(page, "withdrawn-button", { en: "Withdrawn", vi: "Đã rút" });
    await speak(page, "en");
    await row(page, "TWAP orders").getByRole("button", { name: "Version of kimnt93/twap" }).click();
    await page.getByRole("menuitem", { name: /^1\.0\.0/ }).click();
    await pair(dialog, 0, folder);
    await dialog.getByRole("checkbox", { name: "I understand this package runs code on this computer with my rights" }).check({ timeout: 60_000 });
    await confirm(dialog, /^Install kimnt93\/twap 1\.0\.0 \([0-9a-f]{7}\)$/, "Installed kimnt93/twap 1.0.0");

    // The Plugins page: the three, each with its kind, and nothing that is not installed. The terminal counts the same.
    await page.goto(`${own.at}/plugins`);
    await expect(page.getByText("3 installed", { exact: true })).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("row")).toHaveCount(4); // the header, then the plugins
    for (const [title, kind] of [["Yahoo chart", "Page"], ["TWAP orders", "Execution algorithm"], ["Tight spot", "Market profile"]] as const) {
      await expect(page.getByRole("row").filter({ has: page.getByText(title, { exact: true }) }).getByText(kind, { exact: true })).toBeVisible();
    }
    const items = vth(folder, "list")["items"] as { name: string; installed: boolean }[];
    const pages = vth(folder, "js-list")["items"] as { id: string }[];
    expect(items.filter((item) => item.installed)).toHaveLength(2);
    expect(pages).toHaveLength(1);
    await shoot(page, "installed", { en: "3 installed", vi: "3 đã cài" });
    await speak(page, "en");

    // The update asks for nothing new: no box says so, and the one tick is the one every package has.
    await twap.getByRole("button", { name: "Update to 1.1.0 kimnt93/twap" }).click();
    await expect(dialog.getByRole("heading", { name: "Update kimnt93/twap 1.0.0 to 1.1.0" })).toBeVisible({ timeout: 60_000 });
    await expect(dialog.getByText(needs)).toBeVisible({ timeout: 60_000 });
    await expect(dialog.getByText(/^Widened/)).toHaveCount(0);
    await expect(dialog.getByText("vth cannot compare with the installed version")).toHaveCount(0);
    await expect(dialog.getByRole("checkbox")).toHaveCount(1);
    await shoot(page, "update-review", warns);
    await apply(dialog, /^Cập nhật kimnt93\/twap lên 1\.1\.0 \(/, "Đã cập nhật kimnt93/twap lên 1.1.0");
    await speak(page, "en");
    await expect(twap.getByText("Up to date")).toBeVisible({ timeout: 30_000 });

    // The way back is called one.
    await twap.getByRole("button", { name: "Version of kimnt93/twap" }).click();
    await page.getByRole("menuitem", { name: /^1\.0\.0/ }).click();
    await expect(dialog.getByRole("heading", { name: "Roll back kimnt93/twap 1.1.0 to 1.0.0" })).toBeVisible({ timeout: 60_000 });
    await expect(dialog.getByText(needs)).toBeVisible({ timeout: 60_000 });
    await expect(dialog.getByRole("checkbox")).toHaveCount(1);
    await expect(dialog.getByRole("button", { name: /^Roll back kimnt93\/twap to 1\.0\.0 \([0-9a-f]{7}\)$/ })).toBeVisible();
    await shoot(page, "roll-back-review", warns);
    await apply(dialog, /^Quay kimnt93\/twap về 1\.0\.0 \(/, "Đã cài kimnt93/twap 1.0.0"); // pip installs the older package again
    await speak(page, "en");
    await expect(twap.getByRole("button", { name: "Update to 1.1.0 kimnt93/twap" })).toBeVisible({ timeout: 30_000 });
    await page.close();
  } finally {
    await stop(own.child);
    rmSync(folder, { recursive: true, force: true });
  }
});
