import { expect, test } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

// Home and Generate examples on a home with nothing in it. `make web-e2e` seeds its own server, so this spec starts a
// second `vth serve` on an empty temporary home and a free port, and removes both at the end.

const ROOT = resolve(process.cwd(), "..");
const NO_NETWORK = "http://127.0.0.1:9";

let home = "";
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
  home = mkdtempSync(join(tmpdir(), "vth-home-e2e-"));
  const venv = join(ROOT, ".venv", "bin", "python");
  const python = existsSync(venv) ? venv : "python3";
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  const env = { ...process.env, PYTHONPATH: ROOT, http_proxy: NO_NETWORK, https_proxy: NO_NETWORK, all_proxy: NO_NETWORK, no_proxy: "127.0.0.1,localhost" };
  for (const name of ["VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS"]) delete env[name];
  server = spawn(python, ["-m", "vector_trading.cli.main", "serve", "--host", "127.0.0.1", "--port", String(port), "--home", home], { cwd: ROOT, env, stdio: "ignore" });
  await healthy(base, server);
});

test.afterAll(() => {
  server?.kill("SIGTERM");
  if (home) rmSync(home, { recursive: true, force: true });
});

test("an empty home offers Generate examples; the steps finish and Home then shows runs and datasets", async ({ page }) => {
  test.setTimeout(420_000);
  await page.addInitScript(() => localStorage.setItem("vt-first-run", "over"));
  await page.goto(`${base}/`);
  await expect(page.getByText("Nothing here yet.")).toBeVisible();
  await expect(page.getByRole("list", { name: "Now" })).toHaveCount(0);

  // Generate examples asks over Home (SH-31): the page stays where it is.
  await page.getByRole("button", { name: "Generate examples" }).first().click();
  await expect(page).toHaveURL(`${base}/`);

  const confirm = page.getByRole("dialog");
  await expect(confirm).toBeVisible();
  await confirm.getByRole("button", { name: "Generate", exact: true }).click();

  // The progress bar shows while the steps run, and the screen ends on the result.
  await expect(page.getByRole("progressbar").first()).toBeVisible();
  await expect(page.getByText("Examples ready").first()).toBeVisible({ timeout: 360_000 });

  await page.goto(`${base}/`);
  await expect(page.getByText("Nothing here yet.")).toHaveCount(0);
  await expect(page.getByRole("list", { name: "Latest runs" })).toBeVisible();
  await expect(page.getByRole("list", { name: "Latest runs" }).getByRole("listitem").first()).toBeVisible();

  const runs = await (await page.request.post(`${base}/api/v1/cli`, { data: { argv: ["runs", "list", "--page-size", "5"] } })).json();
  expect(runs.ok, JSON.stringify(runs.error)).toBe(true);
  expect(runs.data.items.length).toBeGreaterThan(0);
  const sets = await (await page.request.post(`${base}/api/v1/cli`, { data: { argv: ["data", "list"] } })).json();
  expect(JSON.stringify(sets.data)).toContain("example_sim");
});

/** `vth ARGV` on the spec's own server; the answer's envelope. */
async function cli(page: import("@playwright/test").Page, argv: string[]) {
  const answer = await (await page.request.post(`${base}/api/v1/cli`, { data: { argv } })).json();
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  return answer.data;
}

// After the examples of the test above: the home has alphas, runs, a dataset and agents.
test("Home has the quick actions, the agents, jobs and research cards, and a run that comes in says New until Mark as seen", async ({ page }) => {
  test.setTimeout(180_000);
  await page.clock.install();
  await page.goto(`${base}/`);

  for (const name of ["New alpha", "New backtest", "Download data", "New chat"]) {
    await expect(page.getByRole("button", { name, exact: true })).toBeVisible();
  }
  const figures = page.getByRole("list", { name: "Now" });
  await expect(figures.getByRole("button", { name: /^Agents replying now/ })).toContainText(/of \d+ agents?/);
  for (const name of ["Live accounts", "Agents", "Jobs", "Latest runs", "Research pulse"]) {
    await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  }
  await expect(page.getByRole("list", { name: "Agents" }).getByRole("listitem").first()).toBeVisible();
  await expect(page.getByText("Nothing is running. Backtests, optimizations and downloads show here while they work.")).toBeVisible();
  const pulse = page.getByRole("list", { name: "Research pulse" });
  await expect(pulse).toContainText("Best alpha this week");
  await expect(pulse).toContainText(/Runs this week.*done/);

  // A backtest made outside the page while it is open: the next read of the runs marks the card and the run.
  const shown = await page.getByRole("list", { name: "Latest runs" }).getByRole("listitem").count();
  expect(shown).toBeGreaterThan(0);
  const runs = await cli(page, ["runs", "list", "--page-size", "50"]);
  const library = await cli(page, ["alphas", "library"]);
  const alphas = new Set(library.items.map((item: { name: string }) => item.name));
  const source = runs.items.find((item: { kind: string; alpha: string | null; dataset: string | null }) => item.kind === "backtest" && alphas.has(item.alpha) && item.dataset);
  expect(source, "a backtest of the examples").toBeTruthy();
  await cli(page, ["backtest", "-a", source.alpha, "-d", source.dataset]);
  const newest = (await cli(page, ["runs", "list", "--page-size", "1"])).items[0].id as string;

  // The runs and the research pulse are read from one timer. Here the pulse answers after the runs, so its name joins the
  // Updated line while a person may already press the button beside it: the button keeps its place (CI-13).
  let letIn = () => undefined as void;
  const released = new Promise<void>((done) => (letIn = done));
  let held = 0;
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv?: string[] } | null)?.argv ?? [];
    if (argv[0] === "research" && argv[1] === "summary") {
      held += 1;
      await released;
    }
    await route.continue();
  });
  await page.clock.fastForward(31_000);
  const line = page.getByText(/^Updated: .*Latest runs/);
  const seen = page.getByRole("button", { name: "Mark as seen" });
  await expect(line).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => held).toBeGreaterThan(0);
  await expect(line).not.toContainText("Research pulse");
  const before = await seen.boundingBox();
  letIn();
  await expect(line).toContainText("Research pulse");
  expect(await seen.boundingBox()).toEqual(before);
  const row = page.getByRole("list", { name: "Latest runs" }).getByRole("listitem").filter({ hasText: newest });
  await expect(row.getByText("New", { exact: true })).toBeVisible();

  await seen.click();
  await expect(line).toHaveCount(0);
  await expect(row.getByText("New", { exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: "New backtest", exact: true }).click();
  await expect(page).toHaveURL(`${base}/research/runs/book`);
});

test("the sidebar marks Home on / and no row on Settings or an address that has none", async ({ page }) => {
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await page.goto(`${base}/`);
  await expect(nav.getByRole("link", { name: "Home", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(nav.locator("[aria-current]")).toHaveCount(1);

  for (const path of ["/settings", "/no-such-page"]) {
    await page.goto(`${base}${path}`);
    await expect(nav.getByRole("link", { name: "Home", exact: true })).toBeVisible();
    await expect(nav.locator("[aria-current]"), path).toHaveCount(0);
  }
});
