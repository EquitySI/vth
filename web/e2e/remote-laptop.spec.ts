import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { delimiter, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// A laptop on the main (DIST-03). One temporary home runs two servers: the main's own UI (`vth serve`, local, the
// console where pairing is managed) and `vth serve --remote`, which serves the same web UI to a paired laptop only.
// The main's Devices screen makes an operator code (Pair a new device, the kind Laptop); a second browser context (the laptop, its own cookie jar) opens
// the remote address, gets the pairing page, compares the fingerprint (They differ sends nothing; They match opens the
// form), types the code, ends on the paired page and opens the workspace. The token lives in an HttpOnly
// cookie no script reads; every gateway call carries X-Requested-By; the top bar reads "Remote of e2e-main" and the
// schedules page "Runs on the main only"; Run on works from the laptop as at the main (Setup, Optimize, Download), with a
// worker of this computer that lacks the dataset; the operator scope refuses live trading and
// device management; without the cookie every route family is 401; revoking on the main sends the laptop back to
// the sign-in page. Both servers' web requests go to a closed port, so nothing leaves this computer.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const python = [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";
const NO_NETWORK = "http://127.0.0.1:9";
const SHOTS = "test-results/workers";
const helper = join(here, "workers_offline.py");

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
  const out: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: [join(home, "site"), root].join(delimiter) };
  for (const name of ["VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_REMOTE", "VT_SCHEDULER"]) delete out[name];
  for (const name of ["http_proxy", "https_proxy", "all_proxy"]) out[name] = out[name.toUpperCase()] = NO_NETWORK;
  out.no_proxy = out.NO_PROXY = "127.0.0.1,localhost";
  return out;
}

let home = "";
const servers: ChildProcess[] = [];
let main = "";
let remote = "";

/** `vth <args> --home <home> --json`: the data of the envelope. */
function vth(...args: string[]): any {
  const done = spawnSync(python, ["-m", "vector_trading.cli.main", ...args, "--home", home, "--json"], { cwd: root, env: env(), encoding: "utf8" });
  const last = done.stdout.trim().split("\n").pop() ?? "";
  const envelope = JSON.parse(last) as { ok: boolean; data: any };
  if (!envelope.ok) throw new Error(`vth ${args.join(" ")} failed: ${last}`);
  return envelope.data;
}

async function serve(args: string[]): Promise<string> {
  const port = await freePort();
  const child = spawn(python, ["-m", "vector_trading.cli.main", "serve", "--no-scheduler", "--host", "127.0.0.1", "--port", String(port), "--home", home, ...args], {
    cwd: root,
    env: env(),
    stdio: "ignore",
  });
  servers.push(child);
  for (let attempt = 0; attempt < 600; attempt += 1) {
    try {
      if ((await fetch(`http://127.0.0.1:${port}/healthz`)).ok) return `http://127.0.0.1:${port}`;
    } catch {
      // not up yet
    }
    await new Promise((wait) => setTimeout(wait, 100));
  }
  throw new Error(`vth serve ${args.join(" ")} did not answer /healthz`);
}

/** A worker served on this computer, paired with the main, which gets the sample alpha and dataset. */
async function startWorker(): Promise<void> {
  const port = await freePort();
  const workerHome = join(home, "worker");
  servers.push(spawn(python, [helper, "worker", workerHome, String(port), "e2e-worker"], { cwd: root, env: env(), stdio: "ignore" }));
  for (let attempt = 0; ; attempt += 1) {
    const up = await fetch(`http://127.0.0.1:${port}/healthz`).then(() => true, () => false);
    if (up) break;
    if (attempt > 600) throw new Error("the worker does not answer");
    await new Promise((wait) => setTimeout(wait, 100));
  }
  const done = spawnSync(python, [helper, "setup", home, workerHome, `http://127.0.0.1:${port}`], { cwd: root, env: env(), encoding: "utf8" });
  if (done.status !== 0) throw new Error(`workers_offline.py setup failed: ${done.stderr}`);
}

/** The made-up broker sources of the browser tests (scripts/web_e2e.py) and one symbol list, so Download data has a market. */
function brokerMarket(): void {
  const write = "import sys, pathlib; sys.path.insert(0, 'scripts'); import web_e2e; web_e2e._write_sources(pathlib.Path(sys.argv[1]))";
  const done = spawnSync(python, ["-c", write, join(home, "site")], { cwd: root, env: env(), encoding: "utf8" });
  if (done.status !== 0) throw new Error(`the made-up sources were not written: ${done.stderr}`);
  const lists = join(home, "data", "markets");
  mkdirSync(lists, { recursive: true });
  const symbols = ["BTCUSDT", "ETHUSDT"].map((name, at) => ({ symbol: name, name, category: null, rank: at + 1, value_per_day: 1_000_000_000 / (at + 1), source_market: "spot-usdt" }));
  const list = { schema: "vt.data.market.v1", id: "binance_spot", ranked: "2026-12-08T09:00:00Z", default: ["BTCUSDT", "ETHUSDT"], symbols, changed: null };
  writeFileSync(join(lists, "binance_spot.json"), JSON.stringify(list));
}

/** Run on from the laptop: the control with the worker on Setup and Optimize; a download that needs a login stays at the main. */
async function runOnFromTheLaptop(page: Page) {
  const control = page.getByRole("combobox", { name: /Run on/ });
  const mask = [page.getByText(home, { exact: false })]; // the page names the alpha's file: no local path in a picture
  const line = "e2e-worker has no dataset sample_panel: the main sends it when the job starts.";
  await page.goto(`${remote}/research/alphas/sample_momentum?tab=setup`);
  await page.getByRole("combobox", { name: "Dataset" }).click({ timeout: 60_000 });
  await page.getByRole("option", { name: "sample_panel" }).click();
  await expect(page.getByText("Auto: only ready worker, e2e-worker.")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(line)).toBeVisible();
  await expect(control).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/laptop-setup.png`, mask, maskColor: "#e5e5e5" });
  await page.goto(`${remote}/research/alphas/sample_momentum?tab=optimize`);
  await expect(page.getByText(line)).toBeVisible({ timeout: 60_000 });
  await expect(control).toBeVisible();
  // One --grid for each of its four parameters: the main counted the combinations, so Start is on.
  await expect(page.getByRole("button", { name: "Start", exact: true })).toBeEnabled({ timeout: 30_000 });
  await expect(page.getByText("The settings could not be checked")).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/laptop-optimize.png`, mask, maskColor: "#e5e5e5" });
  await page.goto(`${remote}/research/datasets/download?dataset=binance_spot_1d`);
  await expect(page.getByText("Stays on this main: this download needs your broker login. No credential leaves the main.")).toBeVisible({ timeout: 60_000 });
  await expect(control).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/laptop-download.png` });
}

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  test.setTimeout(180_000);
  home = mkdtempSync(join(tmpdir(), "vth-remote-laptop-"));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  brokerMarket();
  await startWorker();
  // The alpha's last run names the dataset that the Optimize tab starts with.
  vth("backtest", "--alpha", "sample_momentum", "--dataset", "sample_panel");
  remote = await serve(["--remote", "--name", "e2e-main"]);
  main = await serve([]);
});

test.afterAll(async () => {
  for (const server of servers) {
    if (server.exitCode !== null) continue;
    const gone = new Promise((done) => server.once("exit", done));
    server.kill("SIGTERM");
    await Promise.race([gone, new Promise((wait) => setTimeout(wait, 5_000))]);
    if (server.exitCode === null) server.kill("SIGKILL");
  }
  if (home) rmSync(home, { recursive: true, force: true });
});

/** One built file of the UI, as index.html names it. */
function anAsset(): string {
  const index = readFileSync(join(root, "web", "dist", "index.html"), "utf8");
  const found = /\/assets\/[^"']+\.js/.exec(index);
  if (!found) throw new Error("index.html names no script");
  return found[0];
}

/** The gateway call a page makes, with the headers it chooses. */
const call = (page: Page, argv: string[], headers: Record<string, string> = { "X-Requested-By": "vth-web" }) =>
  page.evaluate(
    async ({ argv, headers }) => {
      const response = await fetch("/api/v1/cli", { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify({ argv }) });
      const body = (await response.json()) as { ok?: boolean; error?: { kind?: string } };
      return { status: response.status, ok: body.ok ?? null, kind: body.error?.kind ?? null };
    },
    { argv, headers },
  );

async function refusedWithoutToken(request: APIRequestContext) {
  const asset = anAsset();
  for (const path of ["/", "/runs", asset]) {
    const page = await request.get(`${remote}${path}`, { headers: { Accept: "text/html" } });
    expect(page.status(), path).toBe(401);
    expect(await page.text()).toContain("Pair this laptop with e2e-main");
    const other = await request.get(`${remote}${path}`);
    expect(other.status(), path).toBe(401);
    expect(((await other.json()) as { error: { kind: string } }).error.kind).toBe("UNAUTHORIZED");
  }
  for (const path of ["/api/v1/cli", "/api/v1/cli/stream", "/api/v1/remote/unpair"]) {
    const response = await request.post(`${remote}${path}`, { data: { argv: ["version"] }, headers: { "X-Requested-By": "vth-web" } });
    expect(response.status(), path).toBe(401);
    expect(((await response.json()) as { error: { kind: string } }).error.kind).toBe("UNAUTHORIZED");
  }
  expect((await request.get(`${remote}/api/v1/remote/me`)).status()).toBe(401);
}

test("without a token every route family of the remote server is refused", async ({ playwright }) => {
  const request = await playwright.request.newContext();
  await refusedWithoutToken(request);
  await request.dispose();
});

test("the main pairs a laptop on Devices; the laptop types the code and gets the workspace as an operator", async ({ browser }) => {
  test.setTimeout(180_000);
  const desk = await browser.newPage();
  await desk.goto(`${main}/devices`);
  await desk.getByRole("button", { name: "Pair a new device" }).click({ timeout: 60_000 });
  await desk.getByRole("radio", { name: /^Laptop, scope/ }).check();
  await desk.getByRole("button", { name: "Make a code" }).click();
  const card = desk.locator("div[data-tone]").filter({ has: desk.getByRole("heading", { name: "Pair a laptop" }) }).last();
  await expect(card.getByText(`${remote}/`, { exact: true })).toBeVisible({ timeout: 30_000 });
  const code = (await card.getByText(/^[A-Z0-9]{4}-[A-Z0-9]{4}$/).textContent())?.trim() ?? "";
  expect(code).toMatch(/^[A-Z0-9]{4}-[A-Z0-9]{4}$/);

  const laptop = await browser.newContext();
  const page = await laptop.newPage();
  const sent: { url: string; headers: Record<string, string> }[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/")) sent.push({ url: request.url(), headers: request.headers() });
  });
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  const first = await page.goto(remote);
  expect(first?.status()).toBe(401);
  await expect(page.getByRole("heading", { name: "Pair this laptop with e2e-main" })).toBeVisible();
  // Plain http on loopback: no fingerprint, and the page says so; the code form waits for They match.
  await expect(page.getByText("No fingerprint to compare")).toBeVisible();
  await expect(page.getByLabel("Pairing code")).toBeHidden();
  // They differ: the page stops and sends nothing, no request at all.
  const before = requests.length;
  await page.getByRole("link", { name: "They differ" }).click();
  await expect(page.getByText("Stop: do not pair")).toBeVisible();
  await expect(page.getByLabel("Pairing code")).toBeHidden();
  expect(requests.length).toBe(before);
  await page.getByRole("link", { name: "Compare again" }).click();
  await page.getByRole("link", { name: "They match" }).click();
  expect(requests.length).toBe(before);
  await page.getByLabel("Pairing code").fill(code.toLowerCase().replace("-", ""));
  await page.getByLabel("Name of this laptop").fill("E2E laptop");
  await page.getByRole("button", { name: "Pair" }).click();
  await expect(page.getByRole("heading", { name: "This laptop is paired with e2e-main" })).toBeVisible();
  await expect(page.getByText("e2e-main lists it under Devices as E2E laptop.")).toBeVisible();
  await page.getByRole("link", { name: "Open e2e-main" }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible({ timeout: 60_000 });
  expect(new URL(page.url()).pathname).toBe("/");
  // The top bar says this window is a remote of the main (UX11-25), read from `/remote/me` on the laptop's cookie, and
  // the schedules page says it runs on the main only.
  await expect(page.getByRole("link", { name: "Remote of e2e-main" })).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("[data-stale]")).toHaveCount(0);
  await page.getByRole("link", { name: "Schedules" }).first().click();
  await expect(page.getByRole("button", { name: "Runs on the main only" })).toBeVisible({ timeout: 30_000 });
  const me = sent.find((one) => new URL(one.url).pathname === "/api/v1/remote/me");
  expect(me?.headers["x-requested-by"]).toBe("vth-web");
  expect(me?.headers.authorization).toBeUndefined();
  const isGateway = (one: { url: string }) => new URL(one.url).pathname.startsWith("/api/v1/cli");
  await expect.poll(() => sent.filter(isGateway).length, { timeout: 30_000 }).toBeGreaterThan(0);
  const fromUi = sent.filter(isGateway);

  // The token is in an HttpOnly, SameSite=Strict cookie: no script on the page can read it.
  expect(await page.evaluate(() => document.cookie)).toBe("");
  const cookies = await laptop.cookies(remote);
  expect(cookies.map((cookie) => [cookie.name, cookie.httpOnly, cookie.sameSite])).toEqual([["vth_operator", true, "Strict"]]);

  // The operator scope: reads and halts, never live trading or device management.
  expect(await call(page, ["version"])).toEqual({ status: 200, ok: true, kind: null });
  expect(await call(page, ["live", "run", "x"])).toMatchObject({ status: 403, kind: "FORBIDDEN_COMMAND" });
  expect(await call(page, ["remote", "devices"])).toMatchObject({ status: 403, kind: "FORBIDDEN_COMMAND" });
  // A call on the cookie without the UI's header is refused: a page of another site cannot add it.
  expect(await call(page, ["version"], {})).toMatchObject({ status: 403, kind: "CROSS_SITE_REQUEST" });

  // The UI's own gateway calls carried the header and no token a script holds.
  for (const one of fromUi) {
    expect(one.headers["x-requested-by"]).toBe("vth-web");
    expect(one.headers.authorization).toBeUndefined();
    expect(one.url).not.toContain(cookies[0]?.value ?? "-");
  }

  await runOnFromTheLaptop(page);

  // The main sees the laptop pair; revoking it there sends the laptop back to the sign-in page.
  await expect(desk.getByText("Paired: E2E laptop")).toBeVisible({ timeout: 30_000 });
  const devices = vth("remote", "devices") as { items: { id: string; name: string; platform: string; scope: string }[] };
  const row = devices.items.find((item) => item.name === "E2E laptop");
  expect(row).toMatchObject({ platform: "laptop", scope: "operator" });
  vth("remote", "revoke", row?.id ?? "");
  const again = await page.reload();
  expect(again?.status()).toBe(401);
  await expect(page.getByRole("heading", { name: "Pair this laptop with e2e-main" })).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("this device was revoked on");
  // The sign-in page's CSP lets no script fetch; the revoked cookie, sent by the laptop's own context, is refused.
  const revoked = await laptop.request.post(`${remote}/api/v1/cli`, { data: { argv: ["version"] }, headers: { "X-Requested-By": "vth-web" } });
  expect(revoked.status()).toBe(401);
  expect((await laptop.cookies(remote)).map((cookie) => cookie.name)).toEqual(["vth_operator"]);

  // A wrong code pairs nothing and says how many tries are left.
  await page.getByRole("link", { name: "They match" }).click();
  await page.getByLabel("Pairing code").fill("AAAA-AAAA");
  await page.getByRole("button", { name: "Pair" }).click();
  await expect(page.getByRole("alert")).toContainText("The code is wrong");
  await expect(page.getByRole("alert")).toContainText("4 tries left before e2e-main stops taking codes");
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCount(0);
  await laptop.close();
  await desk.close();
});
