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
<body><pre id="result">running</pre><script src="probe.js"></script></body></html>`;

const PROBE = `(async function () {
  var out = {};
  var note = document.getElementById("result");
  async function blocked(label, run) {
    note.textContent = "running " + label;
    try { await run(); out[label] = "allowed"; } catch (error) { out[label] = "blocked"; }
  }
  await blocked("gateway", function () { return fetch("/api/v1/health"); });
  await blocked("otherHost", function () { return fetch("https://example.org/"); });
  await blocked("localStorage", function () { return localStorage.getItem("vt-sidebar"); });
  await blocked("cookie", function () { if (document.cookie !== "") return Promise.resolve(); throw new Error("none"); });
  note.textContent = "running hello";
  out.query = window.vthQuery;
  out.hello = await vth.hello();
  var datasets = await vth.market.datasets();
  out.dataset = datasets[0];
  out.history = await vth.market.history({ dataset: datasets[0].id, limit: 4 });
  try { await vth.market.history({ dataset: datasets[0].id, limit: 99999 }); out.badLimit = "allowed"; }
  catch (error) { out.badLimit = error.code; }
  await vth.ui.setTitle("Probe finished");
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
      await page.goto(`${base}/plugins/js/${NAME}?view=probe`);
      const frame = page.frameLocator("iframe");
      await expect(frame.locator("#result")).toContainText('"history"', { timeout: 30_000 });
      const result = JSON.parse((await frame.locator("#result").textContent()) ?? "null");
      expect(result.gateway).toBe("blocked");
      expect(result.otherHost).toBe("blocked");
      expect(result.localStorage).toBe("blocked");
      expect(result.cookie).toBe("blocked");
      expect(result.hello).toEqual({ host_api: 1, theme: expect.stringMatching(/^(light|dark)$/), name: NAME, version: "1.0.0" });
      expect(result.dataset.id).toBe("sample_panel");
      const columns = ["datetime", "symbol", "open", "high", "low", "close", "volume"];
      expect(Object.keys(result.history)).toEqual(columns);
      for (const column of columns) expect(result.history[column]).toHaveLength(4);
      expect(result.history.datetime.every((stamp: string) => stamp.endsWith("Z"))).toBe(true);
      expect(result.history.close.every((value: unknown) => typeof value === "number")).toBe(true);
      expect(result.badLimit).toBe("INVALID");
      await expect(page.getByRole("heading", { level: 1, name: "Probe finished" })).toBeVisible();
      await page.close();
    });

    test("the iframe is sandboxed without allow-same-origin and the files carry the manifest's policy", async () => {
      const page = await browser.newPage();
      await page.goto(`${base}/plugins/js/${NAME}`);
      const iframe = page.locator("iframe");
      await expect(iframe).toHaveAttribute("sandbox", "allow-scripts");
      // The frame loads no file of its own: a frame with an opaque origin sends `Origin: null`, which the server's origin
      // guard refuses (Firefox does it for every script). The host inlines the files and the same policy in `srcdoc`.
      expect(await iframe.getAttribute("src")).toBeNull();
      const document = (await iframe.getAttribute("srcdoc")) ?? "";
      expect(document).toContain(`<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src wss://stream.example.com; base-uri 'none'; form-action 'none'">`);
      expect(document).not.toContain("src=");
      const response = await page.request.get(`${base}/plugins-static/${NAME}/folder/index.html`);
      expect(response.headers()["content-security-policy"]).toBe(
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src wss://stream.example.com; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
      );
      expect(response.headers()["x-content-type-options"]).toBe("nosniff");
      await page.close();
    });

    test("the address and its query are the view, and a message that is not from the frame is dropped", async () => {
      const page = await browser.newPage();
      await page.goto(`${base}/plugins/js/${NAME}?view=probe&symbol=AAA`);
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
      await expect(page.getByText("Nothing: the test plugin only reads bars from the host.")).toBeVisible();
      await expect(page.getByText("connect wss://stream.example.com")).toBeVisible();
      const group = page.getByRole("group", { name: "Plugins" });
      await expect(group.getByRole("link", { name: "Test probe" })).toBeVisible();
      await group.getByRole("link", { name: "Test probe" }).click();
      await expect(page).toHaveURL(new RegExp(`/plugins/js/${NAME}$`));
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
  const manifest = JSON.parse(readFileSync(join(work, "plugins-js", NAME, "folder", "vth-plugin.json"), "utf8"));
  expect(manifest.name).toBe(NAME);
});
