import { expect, test, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { createServer, connect } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// Failure handling of jobs placed on a worker (DIST-08), on two machines of one computer: the main (`vth serve`, its
// own UI) and a worker served from its own process (workers_offline.py). Before a job starts, Run on says which dataset
// or plugin the worker lacks (`jobs places`), and that a killed one was not asked. The worker is killed mid-job: the job's page
// says it is unverifiable and may still run, then lost after the stop check fails, and Retry runs it on the main. A
// cancel the dead worker cannot confirm is "Stop sent, not confirmed" until the person marks it lost after a confirm.
// The main itself goes away: the shell keeps the page it read, drawn grey with its actions off, says on every page that
// it is reconnecting, then that the main does not answer as of the last read, and comes back by itself with "Connected
// again" (UX11-25). Everything stays on 127.0.0.1; web requests go to a closed port.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const python = [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";
const helper = join(here, "workers_offline.py");
const NO_NETWORK = "http://127.0.0.1:9";
const SHOTS = "test-results/workers";

function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
}

function env(): NodeJS.ProcessEnv {
  const out: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: root, FAKE_SECONDS: "120" };
  for (const name of Object.keys(out)) if (name.startsWith("VT_")) delete out[name];
  for (const name of ["http_proxy", "https_proxy", "all_proxy"]) out[name] = out[name.toUpperCase()] = NO_NETWORK;
  out.no_proxy = out.NO_PROXY = "127.0.0.1,localhost";
  return out;
}

let work = "";
let mainHome = "";
let workerHome = "";
let mainPort = 0;
let workerPort = 0;
let mainUrl = "";
let nodeId = "";
let mainServer: ChildProcess | null = null;
let workerServer: ChildProcess | null = null;

/** Runs the helper once and returns its last line. */
function help(...args: string[]): string {
  const done = spawnSync(python, [helper, ...args], { cwd: root, env: env(), encoding: "utf8" });
  if (done.status !== 0) throw new Error(`workers_offline.py ${args.join(" ")} failed: ${done.stderr}`);
  return done.stdout.trim().split("\n").pop() ?? "";
}

/** `vth <args> --home <main> --json`: the data of the envelope. */
function vth(...args: string[]): any {
  const done = spawnSync(python, ["-m", "vector_trading.cli.main", ...args, "--home", mainHome, "--json"], { cwd: root, env: env(), encoding: "utf8" });
  const last = done.stdout.trim().split("\n").pop() ?? "";
  return (JSON.parse(last) as { data: any }).data;
}

async function listening(port: number, path: string | null): Promise<void> {
  for (let attempt = 0; attempt < 600; attempt += 1) {
    try {
      if (path === null) {
        await new Promise<void>((done, fail) => {
          const socket = connect(port, "127.0.0.1", () => {
            socket.end();
            done();
          });
          socket.on("error", fail);
        });
        return;
      }
      if ((await fetch(`http://127.0.0.1:${port}${path}`)).ok) return;
    } catch {
      // not up yet
    }
    await new Promise((wait) => setTimeout(wait, 100));
  }
  throw new Error(`nothing answers on 127.0.0.1:${port}`);
}

async function startMain(): Promise<void> {
  mainServer = spawn(python, ["-m", "vector_trading.cli.main", "serve", "--no-scheduler", "--host", "127.0.0.1", "--port", String(mainPort), "--home", mainHome], {
    cwd: root,
    env: env(),
    stdio: "ignore",
  });
  await listening(mainPort, "/healthz");
}

async function startWorker(): Promise<void> {
  workerServer = spawn(python, [helper, "worker", workerHome, String(workerPort), "e2e-worker"], { cwd: root, env: env(), stdio: "ignore" });
  await listening(workerPort, null);
}

/** The children of a process this spec started (Linux): the worker's job child. */
function childrenOf(pid: number): number[] {
  const found: number[] = [];
  try {
    for (const task of readdirSync(`/proc/${pid}/task`)) {
      found.push(...readFileSync(`/proc/${pid}/task/${task}/children`, "utf8").split(/\s+/).filter(Boolean).map(Number));
    }
  } catch {
    // gone already
  }
  return found;
}

/** Stops one of this spec's own processes and waits for it; SIGKILL takes its job children with it, as a power cut. */
async function stop(child: ChildProcess | null, signal: NodeJS.Signals): Promise<void> {
  if (!child || child.exitCode !== null || child.signalCode !== null || child.pid === undefined) return;
  const children = signal === "SIGKILL" ? childrenOf(child.pid) : [];
  const gone = new Promise((done) => child.once("exit", done));
  child.kill(signal);
  await Promise.race([gone, new Promise((wait) => setTimeout(wait, 10_000))]);
  if (child.exitCode === null && child.signalCode === null) child.kill("SIGKILL");
  for (const pid of children) {
    try {
      process.kill(pid, "SIGKILL");
    } catch {
      // ended with its parent
    }
  }
}

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  test.setTimeout(240_000);
  work = mkdtempSync(join(tmpdir(), "vth-workers-offline-"));
  mainHome = join(work, "main");
  workerHome = join(work, "worker");
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  [mainPort, workerPort] = [await freePort(), await freePort()];
  mainUrl = `http://127.0.0.1:${mainPort}`;
  await startWorker();
  nodeId = (JSON.parse(help("setup", mainHome, workerHome, `http://127.0.0.1:${workerPort}`)) as { id: string }).id;
  await startMain();
});

test.afterAll(async () => {
  await stop(workerServer, "SIGKILL");
  await stop(mainServer, "SIGTERM");
  if (work) rmSync(work, { recursive: true, force: true });
});

async function openJob(page: Page, jobId: string) {
  await page.goto(`${mainUrl}/jobs/${jobId}`);
  await expect(page.getByRole("heading", { name: `Job ${jobId}` })).toBeVisible({ timeout: 30_000 });
}

/** The Setup tab of an alpha with the main's sample dataset picked, so Run on asks where it may run. */
async function openSetup(page: Page) {
  await page.goto(`${mainUrl}/research/alphas/sample_momentum?tab=setup`);
  await page.getByRole("combobox", { name: "Dataset" }).click({ timeout: 60_000 });
  await page.getByRole("option", { name: "sample_panel" }).click();
}

test("Run on says what the worker lacks before the job starts: a dataset the main sends, a plugin to install, no answer", async ({ page }) => {
  test.setTimeout(180_000);
  const mask = [page.getByText(mainHome, { exact: false })]; // the page names the alpha's file: no local path in a picture
  await openSetup(page);
  await expect(page.getByText("Auto: only ready worker, e2e-worker.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("e2e-worker has no dataset sample_panel: the main sends it when the job starts.")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/run-on-dataset.png`, mask, maskColor: "#e5e5e5" });

  // An alpha may import no plugin today (the import check refuses it), so the lack is put into the main's own answer.
  await page.route("**/api/v1/cli", async (route) => {
    const { argv } = route.request().postDataJSON() as { argv: string[] };
    if (argv[0] !== "jobs" || argv[1] !== "places") return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    const plugin = { name: "vth-e2e-extra", version: "1.2.0" };
    body.data.needs.plugins = [plugin];
    Object.assign(body.data.workers[0], { ok: false, reasons: ["plugin vth-e2e-extra 1.2.0 is not installed"], missing_plugin: { ...plugin, has: null } });
    return route.fulfill({ response, json: body });
  });
  await openSetup(page);
  await expect(page.getByText("e2e-worker: lacks plugin vth-e2e-extra.", { exact: false })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("combobox", { name: /Run on/ }).click();
  await page.getByRole("option", { name: /e2e-worker/ }).click();
  await expect(page.getByText("e2e-worker lacks plugin vth-e2e-extra 1.2.0. Install it at e2e-worker's own console:")).toBeVisible();
  await expect(page.getByText("vth plugins install vth-e2e-extra")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/run-on-plugin.png`, mask, maskColor: "#e5e5e5" });
  await page.unroute("**/api/v1/cli");
  const answer = vth("jobs", "places", "setup", "--alpha", "sample_momentum", "--dataset", "sample_panel");
  expect(JSON.stringify(answer)).not.toContain(String(workerPort));

  await stop(workerServer, "SIGKILL");
  await openSetup(page);
  await expect(page.getByText("Main: no worker ready.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("e2e-worker: unchecked, not asked.")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/run-on-unchecked.png`, mask, maskColor: "#e5e5e5" });
  await startWorker();
});

test("a killed worker: its job is unverifiable, then lost after the stop check, and Retry runs it on the main", async ({ page }) => {
  test.setTimeout(180_000);
  const jobId = help("submit", mainHome, nodeId);
  await openJob(page, jobId);
  await expect(page.getByText("Running").first()).toBeVisible();

  await stop(workerServer, "SIGKILL");
  expect(JSON.parse(help("check", mainHome, jobId, "3600")).answer).toBe("unverifiable");
  await page.reload();
  await expect(page.getByText("e2e-worker did not answer once. This job may still be running there.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Offline is not proof of stopped", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry" })).toHaveCount(0);
  expect(vth("jobs", "show", jobId).state).toBe("running");

  expect(JSON.parse(help("check", mainHome, jobId, "0")).answer).toBe("lost");
  await expect(page.getByText("Lost").first()).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Retry" }).click();
  await page.getByRole("menuitem", { name: /\(the main\)/ }).click();
  // The retry is a new job that names this one, placed on the main; the page opens it with both attempts.
  await expect(page).toHaveURL(/\/jobs\/jb_\w+$/, { timeout: 60_000 });
  await expect(page).not.toHaveURL(new RegExp(`/jobs/${jobId}$`), { timeout: 60_000 });
  const retried = /\/jobs\/(jb_\w+)$/.exec(page.url())?.[1] ?? "";
  await expect
    .poll(() => {
      const row = vth("jobs", "show", retried);
      return `${row.retry_of} ${row.worker_id} ${row.state}`;
    }, { timeout: 90_000 })
    .toBe(`${jobId} null succeeded`);
  await expect(page.getByRole("table", { name: `Attempts of job ${retried}` }).getByRole("row")).toHaveCount(3, { timeout: 30_000 });
});

test("a stop the worker does not confirm stays unconfirmed until the person marks the job lost", async ({ page }) => {
  test.setTimeout(180_000);
  await startWorker();
  const jobId = help("submit", mainHome, nodeId);
  await stop(workerServer, "SIGKILL");
  await openJob(page, jobId);
  await page.getByRole("button", { name: "Cancel job" }).click();
  await expect(page.getByText("Stop sent, not confirmed")).toBeVisible({ timeout: 30_000 });
  expect(vth("jobs", "show", jobId).state).toBe("running");

  await page.getByRole("button", { name: "Mark as lost anyway" }).click();
  const dialog = page.getByRole("dialog", { name: `Mark job ${jobId} as lost?` });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Keep waiting" }).click();
  await expect(dialog).toHaveCount(0);
  expect(vth("jobs", "show", jobId).state).toBe("running");

  await page.getByRole("button", { name: "Mark as lost anyway" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Mark as lost" }).click();
  await expect(page.getByText("Lost").first()).toBeVisible({ timeout: 30_000 });
  const row = vth("jobs", "show", jobId);
  expect([row.state, row.error.code]).toEqual(["lost", "MARKED_LOST"]);
});

test("the main stops answering: the shell keeps the page it read, says so, and comes back by itself", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto(`${mainUrl}/workers`);
  const table = page.getByRole("table", { name: "Workers" });
  await expect(table.getByText("e2e-worker", { exact: true }).first()).toBeVisible({ timeout: 30_000 });
  // The main's own console: its chip reads `nodes self` and opens Workers.
  await expect(page.getByRole("link", { name: /This is the main/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("[data-stale]")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add worker" })).not.toHaveAttribute("aria-disabled", "true");

  await stop(mainServer, "SIGTERM");
  await expect(page.getByText(/^Reconnecting to /)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("link", { name: /^Main: .+: (reconnecting|offline)$/ })).toBeVisible();
  // The page is its last copy, grey, and an action that needs the main is off with the reason.
  await expect(page.locator("[data-stale]")).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Add worker" })).toHaveAttribute("aria-disabled", "true");
  await expect(page.getByText(/does not answer\. You see the last known state as of /)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/nothing is marked stopped because the main is away/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  await expect(table.getByText("e2e-worker", { exact: true }).first()).toBeVisible();

  await startMain();
  await expect(page.getByText(/does not answer\. You see the last known state/)).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByText(/^Reconnecting to /)).toHaveCount(0);
  await expect(page.getByText(/^Connected again to /)).toBeVisible();
  await expect(page.locator("[data-stale]")).toHaveCount(0);
  await page.getByRole("button", { name: /^Refresh/ }).click();
  await expect(page.getByText(/^Connected again to /)).toHaveCount(0);
  await expect(page.getByRole("link", { name: /This is the main/ })).toBeVisible();
  await expect(table.getByText("e2e-worker", { exact: true }).first()).toBeVisible();
});
