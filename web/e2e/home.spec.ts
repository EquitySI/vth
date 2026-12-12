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
  await page.goto(`${base}/`);
  await expect(page.getByText("Nothing here yet.")).toBeVisible();
  await expect(page.getByRole("list", { name: "Now" })).toHaveCount(0);

  await page.getByRole("button", { name: "Generate examples" }).first().click();
  await expect(page).toHaveURL(`${base}/examples`);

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
