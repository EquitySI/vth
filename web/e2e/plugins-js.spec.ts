import { chromium, expect, firefox, test, type Browser, type BrowserType } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// A JS plugin in the sandbox (Spec 41 section 8), in Chromium and Firefox. The test plugin tries what a plugin must
// not do (the gateway, localStorage, a host that is not in its manifest) and one thing it may do (read bars through
// the host API). It runs on its own server, with a plugin folder and a home that only this file uses, so no other
// spec and no real plugin folder is touched.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const NAME = "test-probe";
// The plugin's id: a folder of the store before the owner folders is the official owner's (Spec 41 section 8.2).
const ID = `equitysi/${NAME}`;
// An official plugin in the layout of section 8.2, `equitysi/<name>/<version>/`, for the address before the owner.
const YAHOO = "yahoo-chart";
const YAHOO_MANIFEST = { ...MANIFEST_BASE(), name: YAHOO, title: "Yahoo chart", host_api: 1, permissions: [], connect: [] };
const YAHOO_INDEX = `<!doctype html><html><head><meta charset="utf-8"><title>yahoo</title></head>
<body><pre id="result">running</pre><script src="hello.js"></script></body></html>`;
const YAHOO_HELLO = `vth.hello().then(function (h) { document.getElementById("result").textContent = JSON.stringify(h); });`;

function MANIFEST_BASE() {
  return { schema: "vth.plugin.v1", version: "1.0.0", entry: "index.html", icon: "chart", sends: "Nothing leaves." };
}

const MANIFEST = {
  schema: "vth.plugin.v1",
  name: NAME,
  title: "Test probe",
  version: "1.0.0",
  entry: "index.html",
  icon: "chart",
  host_api: 1,
  permissions: ["market.read"],
  connect: ["wss://stream.example.com"],
  sends: "Nothing: the test plugin only reads bars from the host.",
};

const INDEX = `<!doctype html><html><head><meta charset="utf-8"><title>probe</title></head>
<body><pre id="result">running</pre><pre id="retried">no</pre><script src="probe.js"></script></body></html>`;

// ?quiet skips the forbidden attempts (they put the tab in "Blocked by policy"); ?status reports a lost connection;
// ?setquery writes the view into the address twice; ?crash throws an error after the first screen.
const PROBE = `(async function () {
  var q = new URLSearchParams(window.vthQuery || "");
  var out = {};
  var note = document.getElementById("result");
  async function blocked(label, run) {
    note.textContent = "running " + label;
    try { await run(); out[label] = "allowed"; } catch (error) { out[label] = "blocked"; }
  }
  if (!q.has("quiet")) {
    await blocked("gateway", function () { return fetch("/api/v1/health"); });
    await blocked("otherHost", function () { return fetch("https://example.org/"); });
    await blocked("localStorage", function () { return localStorage.getItem("vt-sidebar"); });
    await blocked("cookie", function () { if (document.cookie !== "") return Promise.resolve(); throw new Error("none"); });
  }
  out.query = window.vthQuery;
  note.textContent = "running hello";
  out.hello = await vth.hello();
  var datasets = await vth.market.datasets();
  out.dataset = datasets[0];
  out.history = await vth.market.history({ dataset: datasets[0].id, limit: 4 });
  try { await vth.market.history({ dataset: datasets[0].id, limit: 99999 }); out.badLimit = "allowed"; }
  catch (error) { out.badLimit = error.code; }
  await vth.ui.setTitle("Probe finished");
  vth.ui.onRetry(function () {
    document.getElementById("retried").textContent = "yes";
    vth.ui.setStatus({ state: "running" });
  });
  if (q.has("status")) await vth.ui.setStatus({ state: "disconnected", detail: "stream down" });
  if (q.has("setquery")) {
    await vth.ui.setQuery({ symbol: "AAA" });
    await vth.ui.setQuery({ symbol: "AAA", range: "1M" });
  }
  if (q.has("crash")) setTimeout(function () { throw new Error("boom"); }, 50);
  note.textContent = JSON.stringify(out);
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
let server: ChildProcess | undefined;
let base = "";

test.beforeAll(async () => {
  work = mkdtempSync(join(tmpdir(), "vth-plugins-js-"));
  const home = join(work, "home");
  const plugins = join(work, "plugins-js");
  const files = join(plugins, NAME, "folder");
  mkdirSync(home, { recursive: true });
  mkdirSync(files, { recursive: true });
  writeFileSync(join(files, "vth-plugin.json"), JSON.stringify(MANIFEST));
  writeFileSync(join(files, "index.html"), INDEX);
  writeFileSync(join(files, "probe.js"), PROBE);
  const yahoo = join(plugins, "equitysi", YAHOO, "1.0.0");
  mkdirSync(yahoo, { recursive: true });
  writeFileSync(join(yahoo, "vth-plugin.json"), JSON.stringify(YAHOO_MANIFEST));
  writeFileSync(join(yahoo, "index.html"), YAHOO_INDEX);
  writeFileSync(join(yahoo, "hello.js"), YAHOO_HELLO);
  writeFileSync(join(plugins, "equitysi", YAHOO, "current.json"), JSON.stringify({ version: "1.0.0", pinned: false, installed_at: "2026-12-01T00:00:00Z" }));
  if (!existsSync(join(root, "web", "dist", "index.html"))) {
    const built = spawnSync("npm", ["run", "build"], { cwd: join(root, "web"), encoding: "utf8" });
    if (built.status !== 0) throw new Error(`npm run build failed: ${built.stderr}`);
  }
  const env = { ...process.env, PYTHONPATH: root, VT_PLUGINS_JS_DIR: plugins, VT_HOME: "" };
  delete (env as Record<string, string | undefined>).VT_HOME;
  const seeded = spawnSync(python(), ["-m", "vector_trading.cli.main", "data", "sample", "--home", home, "--json"], { cwd: root, env, encoding: "utf8" });
  if (seeded.status !== 0) throw new Error(`data sample failed: ${seeded.stderr || seeded.stdout}`);
  const port = await freePort();
  server = spawn(python(), ["-m", "vector_trading.cli.main", "serve", "--host", "127.0.0.1", "--port", String(port), "--home", home], {
    cwd: root,
    env,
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

const kinds: [string, BrowserType][] = [
  ["chromium", chromium],
  ["firefox", firefox],
];

for (const [label, kind] of kinds) {
  test.describe(label, () => {
    let browser: Browser;
    test.beforeAll(async () => {
      browser = await kind.launch();
    });
    test.afterAll(async () => {
      await browser.close();
    });

    test("the plugin cannot reach the gateway, localStorage or a host outside connect, and reads bars through the host API", async () => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${base}/plugins/${ID}?view=probe`);
      const frame = page.frameLocator("iframe");
      await expect(frame.locator("#result")).toContainText('"history"', { timeout: 30_000 });
      const result = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
      expect(result.gateway).toBe("blocked");
      expect(result.otherHost).toBe("blocked");
      expect(result.localStorage).toBe("blocked");
      expect(result.cookie).toBe("blocked");
      expect(result.hello).toEqual({ host_api: 1, theme: expect.stringMatching(/^(light|dark)$/), owner: "equitysi", name: NAME, version: "1.0.0" });
      expect(result.dataset.id).toBe("sample_panel");
      const columns = ["datetime", "symbol", "open", "high", "low", "close", "volume"];
      expect(Object.keys(result.history)).toEqual(columns);
      for (const column of columns) expect(result.history[column]).toHaveLength(4);
      expect(result.history.datetime.every((stamp: string) => stamp.endsWith("Z"))).toBe(true);
      expect(result.history.close.every((value: unknown) => typeof value === "number")).toBe(true);
      expect(result.badLimit).toBe("INVALID");
      await expect(page.getByRole("heading", { level: 1, name: "Probe finished" })).toBeVisible();
      // The frame's policy stopped what it tried: the tab says so, and Retry now starts the frame again.
      await expect(page.getByText("Blocked by policy").first()).toBeVisible();
      await page.getByRole("button", { name: "Retry now" }).click();
      await expect(frame.locator("#result")).toContainText('"history"', { timeout: 30_000 });
      await expect(page.getByText("Blocked by policy").first()).toBeVisible();
      await page.close();
    });

    test("vth.ui.setStatus shows the state, Retry now reaches the plugin through onRetry", async () => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${base}/plugins/${ID}?quiet=1&status=1`);
      const frame = page.frameLocator("iframe");
      await expect(page.getByText("Disconnected").first()).toBeVisible({ timeout: 30_000 });
      await expect(page.getByText(/stream down/)).toBeVisible();
      await expect(page.getByText("Blocked by policy")).toHaveCount(0);
      await page.getByRole("button", { name: "Retry now" }).click();
      await expect(frame.locator("#retried")).toHaveText("yes");
      await expect(page.getByText("Running").first()).toBeVisible();
      await expect(page.getByRole("button", { name: "Retry now" })).toHaveCount(0);
      await page.close();
    });

    test("vth.ui.setQuery writes the view into the address by replacing it, and does not start the frame again", async () => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${base}/plugins/${ID}?quiet=1&setquery=1`);
      const frame = page.frameLocator("iframe");
      await expect(frame.locator("#result")).toContainText('"history"', { timeout: 30_000 });
      await expect(page).toHaveURL(new RegExp(`/plugins/${ID}\\?symbol=AAA&range=1M$`));
      // Two calls replaced the address: no history entry was added for either.
      expect(await page.evaluate(() => history.length)).toBeLessThanOrEqual(2);
      // The address is the view: a reload gives the frame the query the plugin wrote.
      await page.reload();
      await expect(frame.locator("#result")).toContainText("?symbol=AAA&range=1M", { timeout: 30_000 });
      await page.close();
    });

    test("an error in the plugin shows Stopped, and Retry now starts it again", async () => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${base}/plugins/${ID}?quiet=1&crash=1`);
      await expect(page.getByText("Stopped").first()).toBeVisible({ timeout: 30_000 });
      await page.getByRole("button", { name: "Retry now" }).click();
      await expect(page.getByText("Loading").first().or(page.getByText("Stopped").first())).toBeVisible();
      await page.close();
    });

    test("the iframe is sandboxed without allow-same-origin and the files carry the manifest's policy", async () => {
      const page = await browser.newPage();
      await page.goto(`${base}/plugins/${ID}`);
      const iframe = page.locator("iframe");
      await expect(iframe).toHaveAttribute("sandbox", "allow-scripts");
      // The frame loads no file of its own: a frame with an opaque origin sends `Origin: null`, which the server's origin
      // guard refuses (Firefox does it for every script). The host inlines the files and the same policy in `srcdoc`.
      expect(await iframe.getAttribute("src")).toBeNull();
      const document = (await iframe.getAttribute("srcdoc")) ?? "";
      expect(document).toContain(`<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src wss://stream.example.com; base-uri 'none'; form-action 'none'">`);
      expect(document).not.toContain("src=");
      const response = await page.request.get(`${base}/plugins-static/${ID}/folder/index.html`);
      expect(response.headers()["content-security-policy"]).toBe(
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src wss://stream.example.com; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
      );
      expect(response.headers()["x-content-type-options"]).toBe("nosniff");
      await page.close();
    });

    test("the address and its query are the view, and a message that is not from the frame is dropped", async () => {
      const page = await browser.newPage();
      await page.goto(`${base}/plugins/${ID}?view=probe&symbol=AAA`);
      await expect(page.getByRole("heading", { level: 1, name: "Probe finished" })).toBeVisible({ timeout: 30_000 });
      const probe = JSON.parse((await page.frameLocator("iframe").locator("#result").textContent()) ?? "null");
      expect(probe.query).toBe("?view=probe&symbol=AAA");
      // Posted by the page itself: its source is the window, not the plugin's frame.
      await page.evaluate(() => window.postMessage({ protocol: "vth.plugin.v1", id: 1, method: "ui.setTitle", params: { text: "HIJACKED" } }, "*"));
      await page.waitForTimeout(300);
      await expect(page.getByRole("heading", { level: 1, name: "Probe finished" })).toBeVisible();
      await expect(page.getByRole("heading", { level: 1, name: "HIJACKED" })).toHaveCount(0);
      await page.close();
    });

    test("the plugin is a child of Plugins in the sidebar and is listed in the tab JS plugins", async () => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${base}/plugins?tab=js`);
      await expect(page.getByRole("tab", { name: "JS plugins" })).toHaveAttribute("aria-selected", "true");
      // Under Schedules in the sidebar, beside the System menu's own entry.
      await expect(page.getByRole("link", { name: "Schedules" })).toBeVisible();
      await expect(page.getByText("Nothing: the test plugin only reads bars from the host.")).toBeVisible();
      await expect(page.getByText("connect wss://stream.example.com")).toBeVisible();
      const group = page.getByRole("group", { name: "Plugins" });
      // The child reads the plugin id, `<owner>/<name>`, and opens `/plugins/<owner>/<name>`.
      await expect(group.getByRole("link", { name: ID })).toBeVisible();
      await group.getByRole("link", { name: ID }).click();
      await expect(page).toHaveURL(new RegExp(`/plugins/${ID}$`));
      await page.close();
    });

    test("the address before the owner replaces itself with /plugins/<owner>/<name> and keeps the query", async () => {
      const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
      await page.goto(`${base}/plugins?tab=js`);
      const before = await page.evaluate(() => history.length);
      await page.goto(`${base}/plugins/js/${YAHOO}?view=a`);
      await expect(page).toHaveURL(new RegExp(`/plugins/equitysi/${YAHOO}\\?view=a$`));
      const frame = page.frameLocator("iframe");
      await expect(frame.locator("#result")).toContainText('"owner"', { timeout: 30_000 });
      const hello = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
      expect(hello).toEqual({ host_api: 1, theme: expect.stringMatching(/^(light|dark)$/), owner: "equitysi", name: YAHOO, version: "1.0.0" });
      // A replace, never a push: the goto adds one entry and the redirect none, and going back
      // skips the old address.
      expect(await page.evaluate(() => history.length)).toBe(before + 1);
      await page.goBack();
      await expect(page).toHaveURL(/\/plugins\?tab=js$/);
      await page.close();
    });

    test("the install command is built from checked values and a bad value gives none", async () => {
      const page = await browser.newPage();
      await page.goto(`${base}/plugins?tab=js`);
      await page.getByLabel("Name", { exact: true }).fill("example-chart");
      await page.getByLabel("Repository URL").fill("https://github.com/owner/repository");
      await expect(page.getByText("'vth' plugins js-install 'example-chart' --url 'https://github.com/owner/repository' --folder 'example-chart'")).toBeVisible();
      await page.getByLabel("Repository URL").fill("http://github.com/owner/repository");
      await expect(page.getByText(/A value is not valid/)).toBeVisible();
      await page.close();
    });
  });
}

test("the host reads nothing outside the plugin folder", async () => {
  const response = await fetch(`${base}/plugins-static/${NAME}/folder/..%2f..%2fvth-plugin.json`);
  expect(response.status).toBe(404);
  const page = await fetch(`${base}/plugins-static/equitysi/${YAHOO}/1.0.0/index.html`);
  expect(page.status).toBe(200);
  expect(page.headers.get("content-security-policy")).toContain("connect-src 'none';");
  for (const path of [`equitysi/${YAHOO}/1.0.0/..%2f..%2fx`, `someone/${YAHOO}/1.0.0/index.html`, `js/${YAHOO}/1.0.0/index.html`]) {
    expect((await fetch(`${base}/plugins-static/${path}`)).status).toBe(404);
  }
  const manifest = JSON.parse(readFileSync(join(work, "plugins-js", NAME, "folder", "vth-plugin.json"), "utf8"));
  expect(manifest.name).toBe(NAME);
});
