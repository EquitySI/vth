import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Install in place (UX11-19) in a real browser against a real `vth serve` (install_place.py): the catalog is a git
// repository on disk, read with no network, and the server can pair the page (its terminal is a file, where the spec
// reads the code as a person reads it). A dataset installs from Datasets: pair, confirm, the percent and the log of the
// job, then Cancel stops it before anything was installed. A package installs from the venues, started by the address
// `?install=<id>`: once it is installing Cancel is answered too late, and the install ends with its restart sentence.
// The server holds a job at a stage while a file exists, so the spec presses Cancel at a known point.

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
  test.setTimeout(180_000);
  work = mkdtempSync(join(tmpdir(), "vth-install-in-place-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const port = await freePort();
  server = spawn(python(), [join(here, "install_place.py"), work, "serve", String(port)], {
    cwd: root,
    env: { ...process.env, PYTHONPATH: root },
    stdio: "ignore",
  });
  base = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 600; attempt += 1) {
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

const hold = (name: string) => writeFileSync(join(work, name), "");
const release = (name: string) => rmSync(join(work, name), { force: true });

/** Every request the page sends: none leaves the origin, and the apply calls are counted. */
function watch(page: Page) {
  const seen: string[] = [];
  page.on("request", (request) => seen.push(`${request.method()} ${request.url()}`));
  return {
    seen,
    applies: () => seen.filter((line) => line === `POST ${base}/api/v1/plugins/changes/apply`).length,
    outside: () => seen.filter((line) => !line.split(" ")[1]!.startsWith(base) && !line.split(" ")[1]!.startsWith("data:")),
  };
}

async function open(browser: Browser, address: string) {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  const seen = watch(page);
  await page.goto(`${base}${address}`);
  return { page, seen };
}

/** The codes the server wrote on its terminal, oldest first, as `7KQ2-M9XD`. */
function codes(): string[] {
  const screen = join(work, "terminal.txt");
  const text = existsSync(screen) ? readFileSync(screen, "utf8") : "";
  return [...text.matchAll(/type this code there: ([0-9A-Z]{4}-[0-9A-Z]{4})/g)].map((found) => found[1]!);
}

/** The row of an item and the panel that opens under it. */
const rowOf = (page: Page, section: Locator, title: string) =>
  section.getByRole("listitem").filter({ has: page.getByText(title, { exact: true }) }).first();

/** Read the new code off the terminal, as a person does, and type it into the row's box. */
async function pair(row: Locator, before: number) {
  await expect(row.getByRole("heading", { name: "Pair this page first" })).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => codes().length, { timeout: 15_000 }).toBeGreaterThan(before);
  await row.getByRole("textbox", { name: "Pairing code" }).fill(codes().at(-1)!.toLowerCase());
  await row.getByRole("button", { name: "Pair", exact: true }).click();
}

test("a dataset installs in place on Datasets: pair, confirm, the percent and the log, and Cancel stops it", async ({ browser }) => {
  test.setTimeout(120_000);
  hold("hold-download");
  const { page, seen } = await open(browser, "/research/datasets");
  const section = page.getByRole("region", { name: "Dataset plugins" });
  await expect(section.getByText("VN30 daily", { exact: true })).toBeVisible({ timeout: 30_000 });
  const row = rowOf(page, section, "VN30 daily");
  const before = codes().length;
  await row.getByRole("button", { name: "Install VN30 daily" }).click();
  await pair(row, before);
  await expect(row.getByRole("heading", { name: "Confirm the install of VN30 daily 1.0.0" })).toBeVisible({ timeout: 30_000 });
  await expect(row.getByText("Paired")).toBeVisible();
  await expect(row.getByText("https://api.dnse.com.vn")).toBeVisible();
  // Nothing ran before the confirm button.
  expect(seen.applies()).toBe(0);
  await row.getByRole("button", { name: "Confirm and install" }).click();
  await expect(row.getByRole("heading", { name: "Installing VN30 daily 1.0.0" })).toBeVisible({ timeout: 30_000 });
  expect(seen.applies()).toBe(1);
  // The job is downloading: its percent moved and its log says what it does.
  const bar = row.getByRole("progressbar", { name: "Install progress of VN30 daily" });
  await expect.poll(async () => Number(await bar.getAttribute("aria-valuenow")), { timeout: 30_000 }).toBeGreaterThan(20);
  const log = row.getByRole("log", { name: "Install log of VN30 daily" });
  await expect(log.getByText("download: VN30 1D, 1 of 1 requests")).toBeVisible({ timeout: 30_000 });
  await row.getByRole("button", { name: "Cancel VN30 daily" }).click();
  await expect(row.getByRole("button", { name: /Cancelling/ })).toBeVisible();
  release("hold-download");
  await expect(row.getByRole("heading", { name: "The install of VN30 daily 1.0.0 was cancelled" })).toBeVisible({ timeout: 30_000 });
  await expect(row.getByText("Nothing was installed: this PC is as it was.")).toBeVisible();
  await row.getByRole("button", { name: "Close" }).click();
  await expect(row.getByRole("button", { name: "Install VN30 daily" })).toBeVisible();
  expect(seen.outside()).toEqual([]);
  await page.close();
});

test("a package installs in place on the venues from ?install=: Cancel is too late once it installs, and it asks for a restart", async ({ browser }) => {
  test.setTimeout(180_000);
  hold("hold-execution-install");
  const before = codes().length;
  const { page, seen } = await open(browser, "/live/connectors?install=kimnt93.twap");
  const section = page.getByRole("region", { name: "Connector plugins" });
  const row = rowOf(page, section, "TWAP orders");
  // The address started the install once and left the address.
  await pair(row, before);
  await expect(page).toHaveURL(/\/live\/connectors$/);
  await expect(row.getByRole("heading", { name: "Confirm the install of TWAP orders 1.0.0" })).toBeVisible({ timeout: 60_000 });
  await expect(row.getByText("This runs code on this computer with your rights")).toBeVisible();
  await row.getByRole("button", { name: "Confirm and install" }).click();
  const bar = row.getByRole("progressbar", { name: "Install progress of TWAP orders" });
  // Held while it installs: the stage is Install.
  await expect.poll(async () => bar.getAttribute("aria-valuetext"), { timeout: 120_000 }).toContain("Step 5 of 6: Install");
  await row.getByRole("button", { name: "Cancel TWAP orders" }).click();
  await expect(row.getByText("Too late to cancel: it is installing")).toBeVisible({ timeout: 30_000 });
  await expect(row.getByRole("button", { name: "Cancel TWAP orders" })).toBeDisabled();
  release("hold-execution-install");
  await expect(row.getByRole("heading", { name: "Installed TWAP orders 1.0.0" })).toBeVisible({ timeout: 120_000 });
  await expect(row.getByText("Restart vth serve to load it.")).toBeVisible();
  await expect(row.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  expect(seen.outside()).toEqual([]);
  await page.close();
});
