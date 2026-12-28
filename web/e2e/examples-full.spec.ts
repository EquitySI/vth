import { expect, test, type Page } from "@playwright/test";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { delimiter, join, resolve } from "node:path";

// The first run on a home with nothing in it: `/` shows the welcome, one click sets up the example fund, a reload in the
// middle follows the same job, the bar reaches 15 of 15, and Undo in Settings clears it. `make web-e2e` seeds its own
// server, so this spec starts a second `vth serve` on an empty temporary home and a free port, and removes both at the
// end. That server gets no demo credential, so the sandbox accounts need a secret. The plugins of the two venue accounts
// are installed: the made-up venue of the Python tests stands in for them, in the folder `site`, and no request leaves.

const ROOT = resolve(process.cwd(), "..");
const NO_NETWORK = "http://127.0.0.1:9";
const PLUGINS = `
import sys
from pathlib import Path
from venue_double import write_site
root = Path(sys.argv[1])
print(write_site(root / "site", root / "book", root / "wire", "binance-demo", "dnse-sandbox"))
`;
/** A page that opens reads its data first (Settings looks for every harness), which takes seconds on a busy computer. */
const OPENS = { timeout: 30_000 };

let home = "";
let site = "";
let server: ChildProcess | null = null;
let base = "";

function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const probe = createServer();
    probe.once("error", fail);
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      const port = typeof address === "object" && address ? address.port : 0;
      probe.close(() => done(port));
    });
  });
}

async function healthy(url: string, child: ChildProcess): Promise<void> {
  const until = Date.now() + 60_000;
  while (Date.now() < until) {
    if (child.exitCode !== null) throw new Error(`the server exited early with code ${child.exitCode}`);
    try {
      if ((await fetch(`${url}/healthz`)).ok) return;
    } catch {
      // not listening yet
    }
    await new Promise((wait) => setTimeout(wait, 250));
  }
  throw new Error("the server did not become healthy");
}

test.beforeAll(async () => {
  home = mkdtempSync(join(tmpdir(), "vth-examples-e2e-"));
  const venv = join(ROOT, ".venv", "bin", "python");
  const python = existsSync(venv) ? venv : "python3";
  site = mkdtempSync(join(tmpdir(), "vth-examples-site-"));
  const doubles = [join(ROOT, "tests", "python"), ROOT].join(delimiter);
  const path = execFileSync(python, ["-c", PLUGINS, site], { cwd: ROOT, env: { ...process.env, PYTHONPATH: doubles }, encoding: "utf-8" }).trim();
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: path, http_proxy: NO_NETWORK, https_proxy: NO_NETWORK, all_proxy: NO_NETWORK, no_proxy: "127.0.0.1,localhost" };
  for (const name of Object.keys(env)) {
    if (["VT_HOME", "VT_ALPHAS_DIR", "VT_DEMO_ONLY"].includes(name) || name.startsWith("VT_CONNECTORS")) delete env[name];
  }
  server = spawn(python, ["-m", "vector_trading.cli.main", "serve", "--host", "127.0.0.1", "--port", String(port), "--home", home], { cwd: ROOT, env, stdio: "ignore" });
  await healthy(base, server);
});

test.afterAll(async () => {
  // The home is removed once the server has ended: until then it may still write there.
  if (server && server.exitCode === null) {
    const stopped = new Promise((done) => server?.once("exit", done));
    server.kill("SIGTERM");
    await stopped;
  }
  for (const folder of [home, site]) if (folder) rmSync(folder, { recursive: true, force: true });
});

/** `vth ARGV` on the spec's own server; the answer's data. */
async function cli(page: Page, argv: string[]) {
  const answer = await (await page.request.post(`${base}/api/v1/cli`, { data: { argv } })).json();
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  return answer.data;
}

const fundOf = async (page: Page) => (await cli(page, ["examples", "status"])).fund;
const ended = (value: number) => new RegExp(`^${value} of 15 steps$`);

test("an empty home shows the welcome; one click sets up the example, a reload follows it, and Undo clears it", async ({ page }) => {
  test.setTimeout(600_000);
  await page.goto(`${base}/`);
  await expect(page).toHaveURL(`${base}/welcome`, OPENS);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Welcome to Vector Trading", OPENS);

  await page.getByRole("button", { name: "Set up full example" }).click();
  const bar = page.getByRole("progressbar", { name: "Setup progress" });
  await expect(bar).toBeVisible();
  await expect(page.getByText(/^Job /)).toBeVisible();
  const job = (await fundOf(page)).job.id;

  // The job is the server's: the page that comes back follows the same one.
  await page.reload();
  await expect(page.getByText(`Job ${job}`)).toBeVisible(OPENS);
  await expect(page.getByText("Continuing this job: it does not start again.")).toBeVisible();
  expect((await fundOf(page)).phase).toBe("running");

  await expect(page.getByRole("heading", { name: /^The example is (ready|already set up)$/ })).toBeVisible({ timeout: 420_000 });
  const fund = await fundOf(page);
  expect(fund.job.id).toBe(job);
  expect(fund.phase).toBe("set_up");
  await expect(page.getByText("Items that need you")).toBeVisible();

  await page.getByRole("button", { name: "See what was made" }).click();
  await expect(page).toHaveURL(`${base}/settings?tab=examples`);
  await expect(page.getByText(ended(15))).toBeVisible(OPENS);
  await expect(bar).toHaveAttribute("aria-valuenow", "100");
  await expect(page.getByText("Needs secret").first()).toBeVisible();
  await expect(page.getByText("Not available", { exact: true }).first()).toBeVisible();

  // A run opens by the id the setup got.
  const made = fund.items.find((item: { kind: string; ref: string | null }) => item.kind === "run" && item.ref);
  await page.getByRole("button", { name: /^Alphas, data and runs/ }).click();
  await page.getByRole("button", { name: new RegExp(`^${made.name}`) }).click();
  await expect(page).toHaveURL(new RegExp(`/research/runs/${made.ref}`));

  // Home is Home now, and the example is undone from Settings.
  await page.goto(`${base}/`);
  await expect(page.getByRole("list", { name: "Latest runs" })).toBeVisible(OPENS);
  await expect(page).toHaveURL(`${base}/`);
  await page.goto(`${base}/settings?tab=examples`);
  await page.getByRole("button", { name: "Undo", exact: true }).click(OPENS);
  await page.getByRole("dialog").getByRole("button", { name: "Undo the example" }).click();
  await expect(page.getByText("Removed: all 15 steps of the undo ended")).toBeVisible({ timeout: 180_000 });
  await expect(page.getByRole("progressbar", { name: "Undo progress" })).toHaveAttribute("aria-valuenow", "100");
  await expect(page.getByRole("button", { name: "Set up full example" })).toBeEnabled();
  expect((await fundOf(page)).phase).toBe("undone");
  expect((await cli(page, ["runs", "list"])).total).toBe(0);
  expect(JSON.stringify(await cli(page, ["bots", "list"]))).not.toContain("demo-cio");
});
