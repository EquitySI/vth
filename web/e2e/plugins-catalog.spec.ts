import { expect, test, type Browser, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// The marketplace as the community catalog (PLG-30, the PLG-29 design; UX-08m moved it to /plugins/marketplace), on a server of its own whose catalog is a git
// repository on disk (plugin_catalog.py): no network. The owner's badge, the filters in the address, the detail with
// its install lines, the author's text without its HTML, pictures only from the asset route, the command line the page
// shows accepted by the typed CLI as it is, and no install control on a phone.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const python = () => [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";
const ASSETS = "/api/v1/plugins/assets/";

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

/** `plugin_catalog.py <folder> serve <port>` on a free port, once it answers `/healthz`. */
async function start(folder: string, env: Record<string, string> = {}): Promise<{ child: ChildProcess; at: string }> {
  const port = await freePort();
  const child = spawn(python(), [join(here, "plugin_catalog.py"), folder, "serve", String(port)], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root, ...env },
    stdio: "ignore",
  });
  const at = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 300; attempt += 1) {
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
  work = mkdtempSync(join(tmpdir(), "vth-plugins-catalog-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const started = await start(work);
  server = started.child;
  base = started.at;
});

test.afterAll(async () => {
  await stop(server);
  if (work) rmSync(work, { recursive: true, force: true });
});

/** Every request the page sends, and every alert it raises: none leaves the origin, none is raised. */
function watch(page: Page) {
  const seen: string[] = [];
  const alerts: string[] = [];
  page.on("request", (request) => seen.push(request.url()));
  page.on("dialog", (dialog) => {
    alerts.push(dialog.message());
    void dialog.dismiss();
  });
  return {
    // A picture is drawn from a `blob:` address of this page's own origin: no request leaves it.
    outside: () => seen.filter((url) => !url.startsWith(`${base}/`) && !url.startsWith("data:") && !url.startsWith(`blob:${base}/`)),
    images: () => seen.filter((url) => /\.(png|jpe?g|webp|gif|svg)$/.test(url)),
    alerts: () => alerts,
  };
}

async function open(browser: Browser, at: string, width = 1400) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}${at}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible({ timeout: 30_000 });
  return { page, seen };
}

/** A card of the marketplace, by its title. */
const row = (page: Page, title: string) => page.getByRole("article").filter({ has: page.getByRole("heading", { name: title, exact: true }) });

/** The images on the page: each drawn from the asset route, and each loaded. */
async function pictures(page: Page) {
  return page.locator("img").evaluateAll((images) => images.map((image) => ({ src: image.getAttribute("src") ?? "", loaded: (image as HTMLImageElement).complete && (image as HTMLImageElement).naturalWidth > 0 })));
}

test("the marketplace shows Official for equitysi and Community for any other owner, with covers from the asset route", async ({ browser }) => {
  const { page, seen } = await open(browser, "/plugins/marketplace");
  await expect(row(page, "Yahoo chart")).toBeVisible({ timeout: 30_000 });
  await expect(row(page, "Yahoo chart").getByText("Official - EquitySI")).toBeVisible();
  await expect(row(page, "Yahoo chart").getByText("Community", { exact: true })).toHaveCount(0);
  for (const title of ["DNSE data", "TWAP orders", "Tight spot", "VN30 daily"]) {
    await expect(row(page, title).getByText("Community", { exact: true })).toBeVisible();
    await expect(row(page, title).getByText(/Official/)).toHaveCount(0);
  }
  await expect(row(page, "Binance spot").getByText("Official - EquitySI")).toBeVisible();
  // Under the title: an official one by its name alone, any other as owner and name.
  await expect(row(page, "Yahoo chart").getByText("yahoo-chart", { exact: true })).toBeVisible();
  await expect(row(page, "Yahoo chart").getByText("equitysi/", { exact: true })).toHaveCount(0);
  await expect(row(page, "DNSE data").getByText("kimnt93/", { exact: true })).toBeVisible();
  await expect.poll(async () => (await pictures(page)).filter((one) => one.loaded).length).toBeGreaterThanOrEqual(5);
  for (const one of await pictures(page)) expect(one.src.startsWith(`blob:${base}/`)).toBe(true);
  expect(seen.images().length).toBeGreaterThan(0);
  expect(seen.images().every((url) => url.startsWith(`${base}${ASSETS}`))).toBe(true);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("the filters are the address, and a title opens the detail with them kept", async ({ browser }) => {
  const { page, seen } = await open(browser, "/plugins/marketplace");
  await expect(row(page, "Yahoo chart")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("radio", { name: "Community" }).click();
  await expect(page).toHaveURL(`${base}/plugins/marketplace?source=community`);
  await expect(row(page, "Yahoo chart")).toHaveCount(0);
  await expect(page.getByText("4 of 6")).toBeVisible();
  await page.getByRole("searchbox", { name: "Search the marketplace" }).fill("dnse");
  await expect(page).toHaveURL(`${base}/plugins/marketplace?q=dnse&source=community`);
  await expect(page.getByText("1 of 6")).toBeVisible();
  await row(page, "DNSE data").getByRole("link", { name: "DNSE data", exact: true }).click();
  await expect(page).toHaveURL(`${base}/plugins/marketplace?item=kimnt93/dnse-data&q=dnse&source=community`);
  await expect(page.getByRole("heading", { level: 1, name: "kimnt93/dnse-data", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Marketplace", exact: true }).first().click();
  await expect(page).toHaveURL(`${base}/plugins/marketplace?q=dnse&source=community`);
  await page.reload();
  await expect(page.getByText("1 of 6")).toBeVisible({ timeout: 30_000 });
  expect(seen.outside()).toEqual([]);
  await page.close();
});

const DATES = "test-results/plugins-6702";

test("the newest release comes first when asked, and the detail says when each version came out", async ({ browser }) => {
  const { page, seen } = await open(browser, "/plugins/marketplace");
  await expect(row(page, "Yahoo chart")).toBeVisible({ timeout: 30_000 });
  const titles = () => page.getByRole("article").getByRole("heading").allInnerTexts();
  expect(await titles()).toEqual(["Binance spot", "DNSE data", "Tight spot", "TWAP orders", "VN30 daily", "Yahoo chart"]);
  await page.getByRole("button", { name: /^Sort/ }).click();
  await expect(page.getByRole("menuitemcheckbox")).toHaveText(["Newest", "Name", "Installed first"]);
  await page.getByRole("menuitemcheckbox", { name: "Newest" }).click();
  await expect(page).toHaveURL(`${base}/plugins/marketplace?sort=newest`);
  // Three have a date; the others follow by title.
  await expect.poll(titles).toEqual(["DNSE data", "Tight spot", "Yahoo chart", "Binance spot", "TWAP orders", "VN30 daily"]);
  for (const [locale, table, released, column] of [
    ["en", "Versions of yahoo-chart", "Released 2026-12-10", "Released"],
    ["vi", "Các phiên bản của yahoo-chart", "Phát hành 2026-12-10", "Phát hành"],
  ] as const) {
    await page.goto(`${base}/plugins/marketplace?sort=newest`);
    await page.evaluate((value) => localStorage.setItem("vt-locale", value), locale);
    await page.reload();
    await expect(row(page, "DNSE data")).toBeVisible({ timeout: 30_000 });
    await expect.poll(async () => (await pictures(page)).filter((one) => one.loaded).length).toBeGreaterThanOrEqual(5);
    await page.screenshot({ path: `${DATES}/newest-${locale}.png` });
    await page.goto(`${base}/plugins/marketplace?item=equitysi/yahoo-chart`);
    await expect(page.getByText(released, { exact: true })).toBeVisible({ timeout: 30_000 });
    const versions = page.getByRole("table", { name: table });
    await expect(versions.getByRole("columnheader", { name: column })).toBeVisible();
    await expect(versions.getByRole("row").filter({ hasText: "1.0.0" })).toContainText("2026-11-02");
    await versions.scrollIntoViewIfNeeded();
    await page.screenshot({ path: `${DATES}/released-${locale}.png` });
  }
  await page.evaluate(() => localStorage.setItem("vt-locale", "en"));
  // An entry the repository gives no time for: no line and an empty cell.
  await page.goto(`${base}/plugins/marketplace?item=kimnt93/vn30`);
  await expect(page.getByRole("table", { name: "Versions of kimnt93/vn30" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^Released \d/)).toHaveCount(0);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("the description draws no HTML: a <script> in it is gone, never run, and a note says so", async ({ browser }) => {
  const { page, seen } = await open(browser, "/plugins?item=equitysi/yahoo-chart");
  const description = page.getByRole("region", { name: "Description", exact: true });
  await expect(description).toContainText("Candles of any Yahoo symbol, read through the host.", { timeout: 30_000 });
  await expect(description).toContainText("not bold");
  await expect(description).not.toContainText(/not run|[<>]/);
  await expect(description.getByText("HTML in this README is not shown.")).toBeVisible();
  expect(await description.locator("script, b").count()).toBe(0);
  expect(await page.evaluate(() => [...document.scripts].some((script) => (script.textContent ?? "").includes("not run")))).toBe(false);
  expect(seen.alerts()).toEqual([]);
  await expect(page.getByText("Official - EquitySI").first()).toBeVisible();
  const needs = page.locator("section, div").filter({ has: page.getByRole("heading", { level: 2, name: "What it needs" }) }).last();
  await expect(needs.getByText("stream.example.com")).toBeVisible();
  await expect(needs.getByText("market.read")).toBeVisible();
  await expect.poll(async () => (await pictures(page)).filter((one) => one.loaded).length).toBeGreaterThanOrEqual(1);
  for (const one of await pictures(page)) expect(one.src.startsWith(`blob:${base}/`)).toBe(true);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

/** A command line of the page, run as typed by the CLI the person has, with `more` after it: its `data` and its stderr. */
function run(line: string, ...more: string[]): { data: Record<string, unknown>; stderr: string } {
  return runIn(work, {}, line, ...more);
}

/** The same against the repository of `folder`. */
function runIn(folder: string, env: Record<string, string>, line: string, ...more: string[]): { data: Record<string, unknown>; stderr: string } {
  const ran = spawnSync(python(), [join(here, "plugin_catalog.py"), folder, "cli", ...line.split(" ").slice(1), ...more, "--json"], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root, ...env },
    encoding: "utf8",
    timeout: 120_000,
  });
  const json = ran.stdout
    .split("\n")
    .reverse()
    .find((text) => text.startsWith("{"));
  const answer = json ? (JSON.parse(json) as { data?: Record<string, unknown> }) : {};
  return { data: answer.data ?? {}, stderr: ran.stderr };
}

/** The install line of the detail: a dry run that the CLI accepts as it is. */
function typed(line: string) {
  expect(line.split(" ").slice(0, 3)).toEqual(["vth", "plugins", "install"]);
  return run(line, "--dry-run");
}

for (const [id, version, name] of [
  ["equitysi/yahoo-chart", "1.0.0", "yahoo-chart"],
  ["kimnt93/tight-spot", "1.0.0", "kimnt93/tight-spot"],
  ["kimnt93/vn30", "1.0.0", "kimnt93/vn30"],
] as const) {
  test(`the command line of ${id} ${version} is the one the typed CLI accepts`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1400, height: 900 }, permissions: ["clipboard-read", "clipboard-write"] });
    const page = await context.newPage();
    const seen = watch(page);
    await page.goto(`${base}/plugins/marketplace?item=${id}&version=${version}`);
    await expect(page.getByRole("heading", { level: 1, name, exact: true })).toBeVisible({ timeout: 30_000 });
    const method = page.getByRole("region", { name: "How to install" });
    const shown = (await method.getByLabel("Install command", { exact: true }).innerText()).trim();
    await method.getByRole("button", { name: "Copy Install command" }).click();
    const line = await page.evaluate(() => navigator.clipboard.readText());
    expect(line).toBe(shown);
    expect(line).toBe(`vth plugins install ${id} --version ${version}`);
    const answer = typed(line);
    expect(answer.data, answer.stderr).toMatchObject({ status: "dry_run", name: id });
    expect(seen.outside()).toEqual([]);
    await context.close();
  });
}

test("a dataset shows its recipe, and the CLI accepts each download it offers by hand", async ({ browser }) => {
  const { page, seen } = await open(browser, "/plugins/marketplace?item=kimnt93/vn30");
  const table = page.getByRole("table", { name: "Recipe of kimnt93/vn30" });
  await expect(table).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("3 downloads from 1 host. Live feeds are never started.")).toBeVisible();
  await expect(table.getByRole("row")).toHaveCount(4);
  await expect(table.getByText("group VN30")).toBeVisible();
  await expect(table.getByText("AAA, BBB")).toBeVisible();
  const steps = page.getByRole("region", { name: "How to install" }).getByRole("listitem");
  await expect(steps).toHaveCount(3);
  await expect(steps.nth(0)).toHaveText("The group VN30 is read from dnse when the recipe runs: use the command above.");
  const lines = [];
  for (const at of [1, 2]) lines.push((await steps.nth(at).getByLabel("Command", { exact: true }).innerText()).trim());
  expect(lines).toEqual([
    "vth data download --id vn30 --source dnse --market hose --interval 1d --symbols AAA,BBB --start 2016-01-01",
    "vth data download --id vn30 --source dnse --market hose --interval 1d --symbols CCC --start 2018-01-01 --mode merge",
  ]);
  for (const line of lines) {
    const answer = run(line, "--check");
    expect(answer.data, answer.stderr).toMatchObject({ dataset_id: "vn30", refusals: [] });
  }
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("a package says why it installs from the terminal, keeps its command, and has no dead button", async ({ browser }) => {
  const { page } = await open(browser, "/plugins/marketplace?item=kimnt93.twap");
  await expect(page.getByRole("heading", { level: 1, name: "kimnt93/twap", exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("region", { name: "How to install" }).getByLabel("Install command", { exact: true })).toHaveText("vth plugins install kimnt93/twap --version 1.0.0");
  // This server runs under the spec, not in the foreground of a terminal: it cannot show a pairing code (no_terminal).
  await expect(page.getByText("vth serve does not run in the foreground of a terminal, so it cannot show a pairing code: run this command in a terminal on this PC.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^(Install|Update|Use|Remove)\b/ })).toHaveCount(0);
  await page.close();
});

test("a phone (390 px) has no install control, on the list or on a detail", async ({ browser }) => {
  for (const at of ["/plugins", "/plugins/marketplace", "/plugins?item=equitysi/yahoo-chart", "/plugins?item=equitysi/yahoo-chart&change=install:equitysi/yahoo-chart@1.0.0"]) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    const seen = watch(page);
    await page.goto(`${base}${at}`);
    // Below 1 024 px the web is the app: every address other than its own lands on Chat (SH-14).
    await expect(page).toHaveURL(new RegExp(`^${base}/chat$`));
    await expect(page.locator("[data-platform='app']").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /^(Install|Update|Use|Version|Remove|Pin)/ })).toHaveCount(0);
    await expect(page.getByLabel("Install command", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    expect(seen.outside()).toEqual([]);
    await page.close();
  }
});

// ---- FINAL-7402: a plugin whose only version its author withdrew ----

const SHOTS = "test-results/plugins-7402";
const KINDS = "test-results/plugins-7412";

test("a withdrawn plugin is marked on its card and its page, and its command is one the CLI accepts", async ({ browser }) => {
  test.setTimeout(120_000);
  const releases = { VTH_E2E_RELEASES: "1" };
  const folder = mkdtempSync(join(tmpdir(), "vth-plugins-withdrawn-"));
  const own = await start(folder, releases);
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    for (const [locale, badge, note, versions, needs] of [
      ["en", "Withdrawn", "Not installed", "Versions of kimnt93/old-split", "It names no host. The list is the author's statement; vth does not enforce it."],
      ["vi", "Đã rút", "Chưa cài", "Các phiên bản của kimnt93/old-split", "Không nêu máy chủ nào. Danh sách này là lời khai của tác giả; vth không bắt buộc gói tuân theo."],
    ] as const) {
      await page.goto(`${own.at}/plugins/marketplace?kind=execution`);
      await page.evaluate((value) => localStorage.setItem("vt-locale", value), locale);
      await page.reload();
      const card = row(page, "Old split orders");
      await expect(card.getByText(badge, { exact: true })).toBeVisible({ timeout: 30_000 });
      await expect(card.getByText(note, { exact: true })).toBeVisible();
      await expect(row(page, "TWAP orders").getByText(badge, { exact: true })).toHaveCount(0);
      await expect(card).toContainText("vth plugins install kimnt93/old-split --version 1.0.0 --allow-yanked");
      await page.screenshot({ path: `${SHOTS}/withdrawn-card-${locale}.png` });
      await page.goto(`${own.at}/plugins/marketplace?item=kimnt93.old-split`);
      await expect(page.getByRole("heading", { level: 1, name: "kimnt93/old-split", exact: true })).toBeVisible({ timeout: 30_000 });
      await expect(page.getByText(badge, { exact: true }).first()).toBeVisible();
      await expect(page.getByText(needs)).toBeVisible({ timeout: 30_000 }); // the entry was read
      await expect.poll(async () => (await pictures(page)).every((one) => one.loaded)).toBe(true);
      await page.screenshot({ path: `${SHOTS}/withdrawn-page-${locale}.png` });
      const table = page.getByRole("table", { name: versions });
      await expect(table.getByRole("row").filter({ hasText: "1.0.0" })).toContainText(badge);
      await table.scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${SHOTS}/withdrawn-versions-${locale}.png` });
    }
    await page.evaluate(() => localStorage.setItem("vt-locale", "en"));
    await page.reload();
    const line = (await page.getByRole("region", { name: "How to install" }).getByLabel("Install command", { exact: true }).innerText()).trim();
    expect(line).toBe("vth plugins install kimnt93/old-split --version 1.0.0 --allow-yanked");
    const answer = runIn(folder, releases, line, "--dry-run");
    expect(answer.data, answer.stderr).toMatchObject({ status: "dry_run", name: "kimnt93.old-split" });
    // Without the option of the page's command the terminal refuses it.
    expect(runIn(folder, releases, line.replace(" --allow-yanked", ""), "--dry-run").data).toEqual({});
    await page.close();
  } finally {
    await stop(own.child);
    rmSync(folder, { recursive: true, force: true });
  }
});

test("the kind chips filter what is installed: the address keeps them over a reload, and Back takes a press back", async ({ browser }) => {
  test.setTimeout(120_000);
  const folder = mkdtempSync(join(tmpdir(), "vth-plugins-kinds-"));
  for (const id of ["equitysi/yahoo-chart", "kimnt93/tight-spot"]) {
    const answer = runIn(folder, {}, `vth plugins install ${id}`);
    expect(answer.data, answer.stderr).toMatchObject({ name: id });
  }
  const own = await start(folder);
  try {
    const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
    await page.goto(`${own.at}/plugins`);
    const table = page.getByRole("table", { name: "Plugins" });
    const chips = page.getByRole("group", { name: "Kind" });
    const chip = (word: string) => chips.getByRole("button", { name: new RegExp(`^${word}`) });
    const profile = table.getByRole("row").filter({ hasText: "Tight spot" });
    const chart = table.getByRole("row").filter({ hasText: "Yahoo chart" });
    await expect(profile).toBeVisible({ timeout: 30_000 });
    await expect(chart).toBeVisible();
    await expect(chips.getByRole("button")).toHaveCount(6);
    await expect(chip("Market profile")).toHaveText(/1$/);
    await expect(chip("Connector")).toHaveText(/0$/);
    // The line of each kind.
    await expect(chart).toContainText("Its own tab in the left bar");
    await expect(chart).toContainText("market.read");
    await expect(profile).toContainText("Market");
    await page.screenshot({ path: `${KINDS}/list-en.png` });

    await chip("Market profile").click();
    await expect(page).toHaveURL(`${own.at}/plugins?kind=profile`);
    await expect(page.getByRole("heading", { level: 2, name: "Market profiles", exact: true })).toBeVisible();
    await expect(chart).toHaveCount(0);
    await page.reload();
    await expect(profile).toBeVisible({ timeout: 30_000 });
    await expect(chip("Market profile")).toHaveAttribute("aria-pressed", "true");
    await expect(chart).toHaveCount(0);
    await expect(chip("Market profile")).toHaveText(/1$/);
    await expect.poll(async () => (await pictures(page)).filter((one) => one.loaded).length).toBe(1);
    await page.screenshot({ path: `${KINDS}/profiles-en.png` });
    await page.goBack();
    await expect(page).toHaveURL(`${own.at}/plugins`);
    await expect(chart).toBeVisible();

    // A pasted link of a kind that this PC has none of: the Marketplace opens at the same kind.
    await page.goto(`${own.at}/plugins?kind=dataset`);
    await expect(page.getByRole("heading", { level: 2, name: "No dataset is installed", exact: true })).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: `${KINDS}/no-dataset-en.png` });
    await page.getByRole("button", { name: "Open the Marketplace" }).click();
    await expect(page).toHaveURL(`${own.at}/plugins/marketplace?kind=dataset`);

    await page.goto(`${own.at}/plugins?create=1&kind=connector`);
    await expect(page.getByRole("radio", { name: /^Connector/ })).toBeChecked();
    await page.screenshot({ path: `${KINDS}/create-connector-en.png` });

    await page.evaluate(() => localStorage.setItem("vt-locale", "vi"));
    await page.goto(`${own.at}/plugins?kind=page`);
    await expect(page.getByRole("heading", { level: 2, name: "Trang", exact: true })).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: `${KINDS}/pages-vi.png` });
    await page.close();
  } finally {
    await stop(own.child);
    rmSync(folder, { recursive: true, force: true });
  }
});
