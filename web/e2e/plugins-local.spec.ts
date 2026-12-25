import { chromium, expect, test, type Browser } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// JS plugins that read local data (Spec 41 section 8.6, host API 2), in Chromium. A plugin with `system.read` and
// `usage.read` tries what it must never do (the gateway, a host outside its manifest, localStorage) and then reads the
// figures of this machine and the usage of the chat turns through the host page. A plugin without the permission gets
// PERMISSION, a plugin that declares host API 1 sees no `vth.system`, and a manifest that holds `system.read` and a
// `connect` is refused at install. Every plugin is installed through the install code of `vth plugins js-install`
// (its CLI only runs on a person's terminal), into a folder and a home that only this file uses.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");

const manifest = (name: string, extra: Record<string, unknown>) => ({
  schema: "vth.plugin.v1",
  name,
  title: name,
  version: "1.0.0",
  entry: "index.html",
  icon: "chart",
  host_api: 2,
  permissions: [],
  connect: [],
  sends: "Nothing leaves the machine.",
  ...extra,
});

const INDEX = (script: string) =>
  `<!doctype html><html><head><meta charset="utf-8"><title>probe</title></head><body><pre id="result">running</pre><pre id="usage">none</pre><script src="${script}"></script></body></html>`;

// A plugin with both local permissions: the forbidden attempts first, then the figures, then the live updates.
const MONITOR = `(async function () {
  var out = {};
  var note = document.getElementById("result");
  async function blocked(label, run) {
    try { await run(); out[label] = "allowed"; } catch (error) { out[label] = "blocked"; }
  }
  await blocked("gatewaySystem", function () { return fetch("/api/v1/system/sample"); });
  await blocked("gatewaySystemAsHost", function () { return fetch("/api/v1/system/sample?plugin=vth%2Fmonitor"); });
  await blocked("gatewayUsage", function () { return fetch("/api/v1/usage/summary?plugin=vth%2Fmonitor&group_by=day"); });
  await blocked("otherHost", function () { return fetch("https://example.org/"); });
  await blocked("localStorage", function () { return localStorage.getItem("vt-sidebar"); });
  out.hello = await vth.hello();
  out.sample = await vth.system.sample();
  try { await vth.system.sample({ metrics: ["cpu"] }); out.again = "allowed"; } catch (error) { out.again = error.code; }
  try { await vth.system.sample({ metrics: ["gpu"] }); out.badMetric = "allowed"; } catch (error) { out.badMetric = error.code; }
  out.usage = await vth.usage.summary({ group_by: "harness" });
  var events = [];
  var id = await vth.system.subscribe({ metrics: ["cpu", "memory"], interval_ms: 1000 }, function (sample) { events.push(sample); });
  await new Promise(function (done) {
    var timer = setInterval(function () { if (events.length >= 2) { clearInterval(timer); done(); } }, 100);
  });
  out.subscription = id;
  out.events = events.slice(0, 2);
  await vth.system.unsubscribe(id);
  await vth.usage.subscribe({ group_by: "harness" }, function (data) {
    document.getElementById("usage").textContent = JSON.stringify(data);
  });
  note.textContent = JSON.stringify(out);
})().catch(function (error) { document.getElementById("result").textContent = "FAILED " + error; });`;

// A plugin that declares host API 2 and asks for no permission.
const BARE = `(async function () {
  var out = {};
  async function code(run) { try { await run(); return "allowed"; } catch (error) { return error.code; } }
  out.system = await code(function () { return vth.system.sample(); });
  out.subscribe = await code(function () { return vth.system.subscribe({ metrics: ["cpu"] }); });
  out.usage = await code(function () { return vth.usage.summary({ group_by: "day" }); });
  out.usageSubscribe = await code(function () { return vth.usage.subscribe({ group_by: "day" }); });
  out.hello = await vth.hello();
  document.getElementById("result").textContent = JSON.stringify(out);
})().catch(function (error) { document.getElementById("result").textContent = "FAILED " + error; });`;

// A plugin that declares host API 1: the shim has no vth.system, and a raw request is not found.
const LEGACY = `(async function () {
  var out = { system: typeof vth.system, usage: typeof vth.usage };
  out.raw = await new Promise(function (done) {
    window.addEventListener("message", function listen(event) {
      if (event.data && event.data.id === 777) {
        window.removeEventListener("message", listen);
        done(event.data.error ? event.data.error.code : "answered");
      }
    });
    parent.postMessage({ protocol: "vth.plugin.v1", id: 777, method: "system.sample" }, "*");
  });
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

/** A chat turn the way the chat stores it: the text, the title and the ids hold words no plugin may see. */
const CHAT = `
import sys
from pathlib import Path
from vector_trading.services.chat.harnesses import get_db_path
from vector_trading.services.chat.store import ChatStore
store = ChatStore(get_db_path(Path(sys.argv[1])))
harness, model, usage = sys.argv[2], sys.argv[3], eval(sys.argv[4])
session = store.create_session(harness, model, title="SECRET-TITLE")
store.add_message(session.id, "user", "SECRET-PROMPT")
store.add_message(session.id, "assistant", "SECRET-TEXT", usage=usage, harness=harness, model=model)
`;

const addTurn = (harness: string, model: string, usage: string) => {
  const done = run(CHAT, home, harness, model, usage);
  if (done.status !== 0) throw new Error(`the chat store could not be filled: ${done.stderr}`);
};

function source(name: string, files: Record<string, string>): string {
  const folder = join(work, "sources", name);
  mkdirSync(folder, { recursive: true });
  for (const [file, text] of Object.entries(files)) writeFileSync(join(folder, file), text);
  return folder;
}

function install(name: string, extra: Record<string, unknown>, script: string) {
  const folder = source(name, { "vth-plugin.json": JSON.stringify(manifest(name, extra)), "index.html": INDEX("probe.js"), "probe.js": script });
  return run(INSTALL, name, folder);
}

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-local-"));
  home = join(work, "home");
  plugins = join(work, "plugins-js");
  const userHome = join(work, "user");
  for (const folder of [home, plugins, userHome]) mkdirSync(folder, { recursive: true });
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  // The install code takes its lock under the home of the person: a folder of this test, never the real one.
  env = { ...process.env, VT_PLUGINS_JS_DIR: plugins, HOME: userHome };
  delete env.VT_HOME;

  const seeded = spawnSync(python(), ["-m", "vector_trading.cli.main", "data", "sample", "--home", home, "--json"], { cwd: root, env: { ...env, PYTHONPATH: root }, encoding: "utf8" });
  if (seeded.status !== 0) throw new Error(`data sample failed: ${seeded.stderr || seeded.stdout}`);
  addTurn("claude", "opus", '{"input_tokens": 120, "output_tokens": 30, "total_cost_usd": 0.5}');

  for (const [name, extra, script] of [
    ["monitor", { permissions: ["system.read", "usage.read"] }, MONITOR],
    ["bare", { permissions: [] }, BARE],
    ["legacy", { host_api: 1, permissions: ["market.read"] }, LEGACY],
  ] as const) {
    const done = install(name, extra, script);
    if (done.status !== 0) throw new Error(`the install of ${name} failed: ${done.stderr}`);
  }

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

test("a plugin with system.read cannot reach the gateway, another host or localStorage, and reads the machine through the host", async () => {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto(`${base}/plugins/equitysi/monitor`);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator("#result")).toContainText('"subscription"', { timeout: 45_000 });
  const raw = (await frame.locator("#result").textContent()) ?? "null";
  const result = JSON.parse(raw);

  // The three attempts of the card, and the two ways to the usage route: all refused by the frame's own policy.
  expect(result.gatewaySystem).toBe("blocked");
  expect(result.gatewaySystemAsHost).toBe("blocked");
  expect(result.gatewayUsage).toBe("blocked");
  expect(result.otherHost).toBe("blocked");
  expect(result.localStorage).toBe("blocked");

  expect(result.hello).toEqual({ host_api: 2, theme: expect.stringMatching(/^(light|dark)$/), owner: "equitysi", name: "monitor", version: "1.0.0" });
  const sample = result.sample;
  expect(Object.keys(sample)).toEqual(["at", "cpu", "memory", "disk", "network", "process"]);
  expect(sample.at).toMatch(/Z$/);
  expect(sample.cpu.cores.length).toBeGreaterThan(0);
  expect(sample.memory.total).toBeGreaterThan(sample.memory.used);
  expect(sample.network).toEqual({ rx_bytes_per_s: expect.any(Number), tx_bytes_per_s: expect.any(Number) });
  expect(Object.keys(sample.process)).toEqual(["pid", "cpu_percent", "rss", "threads", "uptime_s"]);
  expect(sample.disk.length).toBeGreaterThan(0);
  for (const disk of sample.disk) expect(["/proc", "/sys"].some((bad) => disk.mount.startsWith(bad)) || disk.fs === "tmpfs").toBe(false);

  expect(result.again).toBe("RATE_LIMITED");
  expect(result.badMetric).toBe("INVALID");
  expect(result.usage.rows).toEqual([{ key: "claude", turns: 1, input_tokens: 120, output_tokens: 30, cache_tokens: null, cost_usd: 0.5, cost_known: true }]);
  expect(result.events).toHaveLength(2);
  for (const event of result.events) expect(Object.keys(event)).toEqual(["at", "cpu", "memory"]);
  expect(result.events[1].at >= result.events[0].at).toBe(true);

  // Nothing of the chat but figures: not the text, the title or an id.
  expect(raw).not.toContain("SECRET");
  // The frame's policy stopped what it tried: the tab says so.
  await expect(page.getByText("Blocked host").first()).toBeVisible();

  // A new turn is stored: the plugin hears a usage event, and it holds both harnesses.
  addTurn("codex", "gpt", '{"input_tokens": 7, "output_tokens": 1}');
  await expect(frame.locator("#usage")).toContainText('"codex"', { timeout: 30_000 });
  const event = JSON.parse((await frame.locator("#usage").textContent()) ?? "null");
  expect(event.rows.map((row: { key: string }) => row.key)).toEqual(["claude", "codex"]);
  expect(event.rows[1]).toMatchObject({ turns: 1, input_tokens: 7, cost_usd: null, cost_known: false });
  expect(JSON.stringify(event)).not.toContain("SECRET");
  await page.close();
});

test("without the permission vth.system.sample() answers PERMISSION, and so does every other call of host API 2", async () => {
  const page = await browser.newPage();
  await page.goto(`${base}/plugins/equitysi/bare`);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator("#result")).toContainText('"hello"', { timeout: 30_000 });
  const result = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
  expect(result).toMatchObject({ system: "PERMISSION", subscribe: "PERMISSION", usage: "PERMISSION", usageSubscribe: "PERMISSION" });
  expect(result.hello.host_api).toBe(2);
  await page.close();
});

test("a plugin that declares host API 1 has no vth.system or vth.usage, and a raw request is not found", async () => {
  const page = await browser.newPage();
  await page.goto(`${base}/plugins/equitysi/legacy`);
  const frame = page.frameLocator("iframe");
  await expect(frame.locator("#result")).toContainText('"hello"', { timeout: 30_000 });
  const result = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
  expect(result).toMatchObject({ system: "undefined", usage: "undefined", raw: "NOT_FOUND" });
  expect(result.hello.host_api).toBe(1);
  await page.close();
});

test("the gateway answers the host page, and a call without the permission or the plugin is refused", async () => {
  const sample = await fetch(`${base}/api/v1/system/sample?plugin=equitysi%2Fmonitor&metrics=cpu`, { headers: { "X-Requested-By": "vth-web" } });
  expect(sample.status).toBe(200);
  expect(Object.keys(await sample.json())).toEqual(["at", "cpu"]);
  for (const path of ["/api/v1/system/sample?plugin=equitysi%2Fbare", "/api/v1/usage/summary?plugin=equitysi%2Flegacy&group_by=day"]) {
    const refused = await fetch(`${base}${path}`, { headers: { "X-Requested-By": "vth-web" } });
    expect(refused.status).toBe(403);
    expect((await refused.json()).error.kind).toBe("PERMISSION");
  }
  // The id is `<owner>/<name>` in the query; a bare name is refused; a path never names the plugin.
  const bare = await fetch(`${base}/api/v1/system/sample?plugin=monitor&metrics=cpu`, { headers: { "X-Requested-By": "vth-web" } });
  expect(bare.status).toBe(422);
  const full = await fetch(`${base}/api/v1/system/sample?plugin=vth%2Fmonitor&metrics=cpu`, { headers: { "X-Requested-By": "vth-web" } });
  expect(full.status).toBe(200);
  const other = await fetch(`${base}/api/v1/system/sample?plugin=someone%2Fmonitor`, { headers: { "X-Requested-By": "vth-web" } });
  expect(other.status).toBe(404);
  const bad = await fetch(`${base}/api/v1/system/sample?plugin=vth%2Fmonitor%2Fx`, { headers: { "X-Requested-By": "vth-web" } });
  expect(bad.status).toBe(422);
  for (const path of ["/api/v1/system/sample/vth/monitor", "/api/v1/system/vth/monitor/sample"]) {
    // Not an API route: the page fallback (HTML) or a 404, never a sample.
    const answer = await fetch(`${base}${path}`, { headers: { "X-Requested-By": "vth-web" } });
    expect(answer.status === 404 || (answer.headers.get("content-type") ?? "").startsWith("text/html")).toBe(true);
    expect(await answer.text()).not.toContain('"cpu"');
  }
  const missing = await fetch(`${base}/api/v1/system/sample?plugin=equitysi%2Fnobody`, { headers: { "X-Requested-By": "vth-web" } });
  expect(missing.status).toBe(404);
});

test("a manifest with system.read and a connect is refused at install, and nothing is copied", async () => {
  for (const permission of ["system.read", "usage.read"]) {
    const name = `leaky-${permission.split(".")[0]}`;
    const done = install(name, { permissions: [permission], connect: ["https://example.org"] }, "// never installed");
    expect(done.status).not.toBe(0);
    expect(done.stderr).toContain("connect must be empty");
    expect(readdirSync(plugins)).not.toContain(name);
  }
  // The same plugin with an empty connect is accepted.
  expect(install("quiet", { permissions: ["system.read"] }, "// installed").status).toBe(0);
  expect(readdirSync(plugins)).toContain("quiet");
});
