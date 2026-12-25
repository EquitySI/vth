import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// The README of a plugin as its page (FINAL-5112), on a server of its own whose catalog is a git repository on disk in
// the form of index version 2 (plugin_catalog.py): no network. The README of a plugin that is not installed, read at the
// commit of its release, with a picture between its words; the same after an install by click; and a README that tries to
// run code and to reach another host.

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

const SHOTS = "test-results/plugins-readme";

let work = "";
let server: ChildProcess | undefined;
let base = "";

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-readme-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const port = await freePort();
  server = spawn(python(), [join(here, "plugin_catalog.py"), work, "serve", String(port)], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root, VTH_E2E_CATALOG: "v2" },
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

/** Every request the page sends and every dialog it raises. */
function watch(page: Page) {
  const seen: string[] = [];
  const dialogs: string[] = [];
  page.on("request", (request) => seen.push(request.url()));
  page.on("dialog", (dialog) => {
    dialogs.push(dialog.message());
    void dialog.dismiss();
  });
  return {
    // A picture is drawn from a `blob:` address of this page's own origin: no request leaves it.
    outside: () => seen.filter((url) => !url.startsWith(`${base}/`) && !url.startsWith("data:") && !url.startsWith(`blob:${base}/`)),
    dialogs: () => dialogs,
  };
}

async function open(browser: Browser, id: string) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const seen = watch(page);
  await page.goto(`${base}/plugins?item=${id}`);
  const readme = page.getByRole("region", { name: "README", exact: true });
  await expect(readme).toBeVisible({ timeout: 30_000 });
  return { page, seen, readme };
}

/** A picture of the README once it is loaded: its own size, and the box it is drawn in. */
async function drawn(readme: Locator, name: string) {
  const image = readme.locator("img").and(readme.getByRole("img", { name, exact: true }));
  await expect(image).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => image.evaluate((one: HTMLImageElement) => one.naturalWidth)).toBeGreaterThan(0);
  return image.evaluate((one: HTMLImageElement) => {
    const { width, height, top, bottom } = one.getBoundingClientRect();
    return { src: one.src, natural: [one.naturalWidth, one.naturalHeight], width, height, top, bottom, fit: getComputedStyle(one).objectFit };
  });
}

/** The whole shape of the picture is on the page: the box has its ratio, and nothing is cut away. */
function expectWhole(picture: Awaited<ReturnType<typeof drawn>>) {
  expect(picture.src.startsWith(`blob:${base}/`)).toBe(true);
  expect(picture.fit).not.toBe("cover");
  expect(picture.width / picture.height).toBeCloseTo(picture.natural[0]! / picture.natural[1]!, 1);
}

/** Where the words stand on the page. */
const box = async (words: Locator) => (await words.boundingBox())!;

test("a plugin that is not installed shows its README with the picture between its words, whole", async ({ browser }) => {
  const { page, seen, readme } = await open(browser, "kimnt93.twap");
  const picture = await drawn(readme, "Ten child orders over one hour");
  // The catalog does not list this picture: it is read at the commit of the release, as its README is.
  expect(picture.natural).toEqual([800, 300]);
  expectWhole(picture);
  const before = await box(readme.getByText("Splits one order into child orders"));
  const after = await box(readme.getByRole("heading", { level: 2, name: "When to use it" }));
  expect(before.y + before.height).toBeLessThanOrEqual(picture.top);
  expect(picture.bottom).toBeLessThanOrEqual(after.y);
  await expect(readme.getByRole("table")).toContainText("Large, no hurry");
  await expect(page.getByText("Not installed").first()).toBeVisible();
  // The front matter is the listing, not the text, and its change log is the Changelog.
  await expect(readme).not.toContainText("license");
  await expect(page.getByLabel("Changelog", { exact: true })).toContainText("the first release.");
  await page.screenshot({ path: `${SHOTS}/not-installed.png` });
  expect(seen.dialogs()).toEqual([]);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("a plugin installed by click shows its badge and the picture inside its README", async ({ browser }) => {
  const { page, seen, readme } = await open(browser, "equitysi/yahoo-chart");
  await expect(page.getByText("Not installed").first()).toBeVisible();
  await page.getByRole("button", { name: /^Install 1\.1\.0/ }).click();
  const dialog = page.getByRole("dialog");
  const apply = dialog.getByRole("button", { name: /^Install yahoo-chart 1\.1\.0 \([0-9a-f]{7}\)$/ });
  await expect(apply).toBeEnabled({ timeout: 30_000 });
  await apply.click();
  await expect(dialog.getByText("Installed yahoo-chart 1.1.0", { exact: true })).toBeVisible({ timeout: 30_000 });
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("main").getByText("Installed 1.1.0", { exact: true }).first()).toBeVisible({ timeout: 30_000 });
  expectWhole(await drawn(readme, "The chart of one symbol"));
  await expect(readme.getByRole("listitem")).toHaveText(["Open the panel.", "Type a symbol, such as AAPL."]);
  await page.screenshot({ path: `${SHOTS}/installed.png` });
  expect(seen.dialogs()).toEqual([]);
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("a hostile README runs nothing, draws no element of its own and reaches no other host", async ({ browser }) => {
  const { page, seen, readme } = await open(browser, "kimnt93/dnse-data");
  await expect(readme.getByText("Words before.")).toBeVisible({ timeout: 30_000 });
  await expect(readme.getByText("Words after.")).toBeVisible();
  await expect(readme.getByText("HTML in this README is not shown.")).toBeVisible();
  await expect(readme.locator("script, style, iframe, form, input, img, [onerror]")).toHaveCount(0);
  for (const name of ["Tracker", "Drawing", "Up"]) await expect(readme.getByText(`Picture not shown: ${name}`)).toBeVisible();
  // One link is left, with the address it really has in its words; the other targets are words.
  await expect(readme.getByRole("link")).toHaveCount(1);
  await expect(readme.getByRole("link")).toHaveAttribute("href", "https://evil.example/login");
  await expect(readme.getByRole("link")).toContainText("https://evil.example/login");
  await expect(readme).not.toContainText("good.example");
  await expect(readme).toContainText("Run it and read a file, then");
  expect(seen.dialogs()).toEqual([]);
  expect(seen.outside()).toEqual([]);
  await page.close();
});
