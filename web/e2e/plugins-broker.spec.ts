import { chromium, expect, test, type Browser } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// A JS plugin that reads a connected broker account (Spec 41 section 8.7, host API 3), in Chromium. Two accounts of
// the bundled `fake` connector (no network, no money): a SANDBOX one with an open order and a fill, and a LIVE one. The
// plugin reads them through the host page only; a plugin without `broker.read`, or of another owner, gets PERMISSION; a
// manifest with `broker.read` and a `connect` is refused at install; reading the LIVE account shows the banner. Every
// file lives in a folder and a home that only this file uses.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");

const manifest = (name: string, extra: Record<string, unknown>) => ({
  schema: "vth.plugin.v1",
  name,
  title: name,
  version: "1.0.0",
  entry: "index.html",
  icon: "chart",
  host_api: 3,
  permissions: ["broker.read"],
  connect: [],
  sends: "Nothing leaves the machine.",
  ...extra,
});

const INDEX = `<!doctype html><html><head><meta charset="utf-8"><title>account</title></head><body><pre id="result">running</pre><pre id="event">none</pre><script src="probe.js"></script></body></html>`;

// Reads the account the address names (?account=SANDBOX or LIVE), one call a second, then one live update.
const ACCOUNT = `(async function () {
  var out = {};
  var wait = function () { return new Promise(function (done) { setTimeout(done, 1100); }); };
  async function blocked(label, run) { try { await run(); out[label] = "allowed"; } catch (error) { out[label] = "blocked"; } }
  await blocked("gateway", function () { return fetch("/api/v1/broker-read/accounts?plugin=account"); });
  await blocked("otherHost", function () { return fetch("https://example.org/"); });
  out.methods = Object.keys(vth.broker).sort();
  out.raw = await new Promise(function (done) {
    window.addEventListener("message", function listen(event) {
      if (event.data && event.data.id === 901) {
        window.removeEventListener("message", listen);
        done(event.data.error ? event.data.error.code : "answered");
      }
    });
    parent.postMessage({ protocol: "vth.plugin.v1", id: 901, method: "broker.submit", params: { account_id: "acct-0000000000000000" } }, "*");
  });
  var wanted = new URLSearchParams(window.vthQuery || "").get("account") || "SANDBOX";
  out.accounts = await vth.broker.accounts();
  var account = out.accounts.filter(function (row) { return row.environment === wanted; })[0];
  await wait();
  out.snapshot = await vth.broker.snapshot({ account_id: account.account_id });
  await wait();
  out.quote = await vth.broker.quote({ account_id: account.account_id, symbol: "BTCUSDT" });
  await wait();
  try { await vth.broker.subscribe({ account_id: account.account_id, interval_ms: 1000 }); out.fast = "allowed"; }
  catch (error) { out.fast = error.code; }
  await wait();
  await vth.broker.subscribe({ account_id: account.account_id, interval_ms: 2000 }, function (data) {
    document.getElementById("event").textContent = JSON.stringify(data);
  });
  document.getElementById("result").textContent = JSON.stringify(out);
})().catch(function (error) { document.getElementById("result").textContent = "FAILED " + error; });`;

// A plugin of host API 3 that asks for no permission, or one that holds it under another owner.
const REFUSED = `(async function () {
  var out = {};
  try { await vth.broker.accounts(); out.accounts = "allowed"; } catch (error) { out.accounts = error.code; }
  out.hello = await vth.hello();
  document.getElementById("result").textContent = JSON.stringify(out);
})().catch(function (error) { document.getElementById("result").textContent = "FAILED " + error; });`;

function freePort(): Promise<number> {
  return new Promise((done, fail) => {
    const server = createServer();
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
}

const python = () => [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";

let work = "";
let home = "";
let plugins = "";
let server: ChildProcess | undefined;
let base = "";
let env: NodeJS.ProcessEnv = {};

const run = (code: string, ...args: string[]) => spawnSync(python(), ["-c", code, ...args], { cwd: root, env: { ...env, PYTHONPATH: root }, encoding: "utf8" });

/** The install code of `vth plugins js-install --path`: the same checks, no terminal needed. */
const INSTALL = `
import sys
from vector_trading.services import plugin_js
name, path = sys.argv[1], sys.argv[2]
plugin_js.js_install(name, url=None, commit=None, path=path, folder=None, dry_run=False, notice=lambda line: None, progress=lambda *a, **k: None)
`;

/** The fixture accounts: the bundled fake connector, signed in by the service. The SANDBOX one gets one open order and
 *  one fill through the service's own guard (a test fixture on the fake; no plugin code can do this). */
const ACCOUNTS = `
import asyncio, sys
from pathlib import Path
from vector_trading.connectors.service import ConnectorService

async def main(home):
    service = ConnectorService(Path(home))
    keys = {"api_key": "FIXTURE-KEY", "api_secret": "FIXTURE-SECRET"}
    service.add_account("fake:paper", environment="SANDBOX", fields=keys)
    service.add_account("fake:real", environment="LIVE", fields=keys)
    await service.auth("fake:paper")
    await service.auth("fake:real")
    service.enable_live("fake:paper", max_order_value="1000", caps_currency="USDT")
    limit = {"client_order_id": "e2e-open", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT", "qty": "0.001", "limit_price": "30000"}
    market = {"client_order_id": "e2e-fill", "symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "qty": "0.001"}
    for order in (limit, market):
        done = await service.submit("fake:paper", order, dry_run=False)
        assert done.get("ack"), done
    await service.aclose()

asyncio.run(main(sys.argv[1]))
`;

function source(name: string, files: Record<string, string>): string {
  const folder = join(work, "sources", name);
  mkdirSync(folder, { recursive: true });
  for (const [file, text] of Object.entries(files)) writeFileSync(join(folder, file), text);
  return folder;
}

function install(name: string, extra: Record<string, unknown>, script: string) {
  const folder = source(name, { "vth-plugin.json": JSON.stringify(manifest(name, extra)), "index.html": INDEX, "probe.js": script });
  return run(INSTALL, name, folder);
}

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-broker-"));
  home = join(work, "home");
  plugins = join(work, "plugins-js");
  const userHome = join(work, "user");
  for (const folder of [home, plugins, userHome]) mkdirSync(folder, { recursive: true });
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  // The fake connector keeps its order book under VT_HOME, so the fixture and the server read the same one.
  env = { ...process.env, VT_PLUGINS_JS_DIR: plugins, HOME: userHome, VT_HOME: home };

  const accounts = run(ACCOUNTS, home);
  if (accounts.status !== 0) throw new Error(`the fixture accounts failed: ${accounts.stderr || accounts.stdout}`);
  for (const [name, extra, script] of [
    ["account", {}, ACCOUNT],
    ["bare", { permissions: [] }, REFUSED],
  ] as const) {
    const done = install(name, extra, script);
    if (done.status !== 0) throw new Error(`the install of ${name} failed: ${done.stderr}`);
  }
  // The same plugin under another owner: broker.read goes to the official owner's plugins only.
  const other = join(plugins, "kimnt93", "account", "1.0.0");
  mkdirSync(other, { recursive: true });
  writeFileSync(join(other, "vth-plugin.json"), JSON.stringify(manifest("account", {})));
  writeFileSync(join(other, "index.html"), INDEX);
  writeFileSync(join(other, "probe.js"), REFUSED);
  writeFileSync(join(plugins, "kimnt93", "account", "current.json"), JSON.stringify({ version: "1.0.0", pinned: false, installed_at: "2026-12-01T00:00:00Z" }));

  const port = await freePort();
  server = spawn(python(), ["-m", "vector_trading.cli.main", "serve", "--host", "127.0.0.1", "--port", String(port), "--home", home], {
    cwd: root,
    env: { ...env, PYTHONPATH: root },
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

test.afterAll(() => {
  server?.kill("SIGTERM");
  if (work) rmSync(work, { recursive: true, force: true });
});

let browser: Browser;
test.beforeAll(async () => {
  browser = await chromium.launch();
});
test.afterAll(async () => {
  await browser.close();
});

test("a SANDBOX account shows its positions, open orders and fills through the host, and nothing can order", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto(`${base}/plugins/equitysi/account?account=SANDBOX`);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator("#result")).toContainText('"snapshot"', { timeout: 45_000 });
  const raw = (await frame.locator("#result").textContent()) ?? "null";
  const result = JSON.parse(raw);

  expect(result.gateway).toBe("blocked");
  expect(result.otherHost).toBe("blocked");
  // The shim has the five reads and nothing else; a raw order request is no method at all.
  expect(result.methods).toEqual(["accounts", "quote", "snapshot", "subscribe", "unsubscribe"]);
  expect(result.raw).toBe("INVALID");

  expect(result.accounts.map((row: { environment: string; name: string }) => [row.environment, row.name])).toEqual([
    ["SANDBOX", "paper"],
    ["LIVE", "real"],
  ]);
  for (const row of result.accounts) expect(row.account_id).toMatch(/^acct-[0-9a-f]{16}$/);
  const snapshot = result.snapshot;
  expect(Object.keys(snapshot)).toEqual(["at", "cash", "positions", "open_orders", "fills"]);
  expect(snapshot.positions.map((row: { symbol: string }) => row.symbol)).toContain("BTCUSDT");
  expect(snapshot.open_orders.map((row: { client_order_id: string }) => row.client_order_id)).toEqual(["e2e-open"]);
  expect(snapshot.open_orders[0]).toMatchObject({ side: "BUY", type: "LIMIT", qty: "0.001", filled: "0", price: "30000" });
  expect(snapshot.fills.map((row: { client_order_id: string }) => row.client_order_id)).toEqual(["e2e-fill"]);
  expect(Object.keys(result.quote)).toEqual(["bid", "ask", "bid_size", "ask_size", "at"]);
  expect(result.fast).toBe("INVALID");
  // Nothing of the credentials, or of the account key, reaches the frame.
  expect(raw).not.toContain("FIXTURE-");
  expect(raw).not.toContain("fake:paper");

  // A live update every 2 seconds, with the full snapshot.
  await expect(frame.locator("#event")).toContainText('"open_orders"', { timeout: 15_000 });
  // A SANDBOX account shows no LIVE banner.
  await expect(page.getByText("LIVE account, read only")).toHaveCount(0);
  await page.close();
});

test("reading a LIVE account shows the banner LIVE account, read only", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto(`${base}/plugins/equitysi/account?account=LIVE`);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator("#result")).toContainText('"snapshot"', { timeout: 45_000 });
  await expect(page.getByText("LIVE account, read only")).toBeVisible();
  const result = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
  expect(result.snapshot.open_orders).toEqual([]);
  await page.close();
});

test("a plugin without broker.read, or of another owner, gets PERMISSION", async () => {
  for (const address of ["/plugins/equitysi/bare", "/plugins/kimnt93/account"]) {
    const page = await browser.newPage();
    await page.goto(`${base}${address}`);
    const frame = page.frameLocator("iframe");
    await expect(frame.locator("#result")).toContainText('"hello"', { timeout: 30_000 });
    const result = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
    expect(result.accounts, address).toBe("PERMISSION");
    expect(result.hello.host_api).toBe(3);
    await page.close();
  }
  // The server refuses the same, so the check does not depend on the page.
  const headers = { "X-Requested-By": "vth-web" };
  for (const plugin of ["equitysi/bare", "kimnt93/account"]) {
    const refused = await fetch(`${base}/api/v1/broker-read/accounts?plugin=${encodeURIComponent(plugin)}`, { headers });
    expect(refused.status).toBe(403);
    expect((await refused.json()).error.kind).toBe("PERMISSION");
  }
});

test("a manifest with broker.read and any connect is refused at install, and nothing is copied", async () => {
  const done = install("leaky", { connect: ["https://example.org"] }, "// never installed");
  expect(done.status).not.toBe(0);
  expect(done.stderr).toContain("connect must be empty");
  expect(JSON.stringify(readdirSync(plugins, { recursive: true }))).not.toContain("leaky");
});
