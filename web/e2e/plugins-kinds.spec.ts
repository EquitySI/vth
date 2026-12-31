import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { closeSync, existsSync, mkdtempSync, openSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

// The kinds of a plugin on the Plugins page (FINAL-7609), on a server of its own that can pair its page
// (plugin_catalog.py): its catalog is a git repository on disk of index version 4, with a chat harness of two releases
// and a line of a kind that no vth knows. The harness goes the whole way from the page: installed from the starter group
// Chat, updated, rolled back and removed, each through its review. Its package is the demo harness of the plugin
// checker, built by pip into the fixture's own Python environment; the program it starts is a script. No network.

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, "..", "..");
const python = [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";

const SERVER = `
import json, os, sys
from pathlib import Path
here, work, port = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, str(here))
import plugin_catalog as shelf
if len(sys.argv) == 4:
    own = str(shelf._venv(work))
    os.execv(own, [own, "-c", os.environ["VTH_E2E_KINDS"], *sys.argv[1:], "own"])
from vector_trading.extensions.check import FIXTURES
from vector_trading.services import plugin_starter
shelf._home(work)
program = work / "bin" / "demo-agent"
program.parent.mkdir()
program.write_text(f"#!{sys.executable}\\nimport json, sys\\nprint(json.dumps({{'text': 'echo: ' + sys.argv[-1]}}))\\n")
program.chmod(0o755)
os.environ["PATH"] = f"{program.parent}:/usr/bin:/bin"
entry = FIXTURES / "_base" / "harness"
code = "src/vth/community_kimnt93/demo/__init__.py"
build = '[build-system]\\nrequires = ["setuptools>=77"]\\nbuild-backend = "setuptools.build_meta"\\n\\n'
where = '\\n[tool.setuptools.packages.find]\\nwhere = ["src"]\\n'
def release(version):
    texts = {"pyproject.toml": build + (entry / "pyproject.toml").read_text() + where, code: (entry / code).read_text() + f'\\nVERSION = "{version}"\\n'}
    texts["pyproject.toml"] = texts["pyproject.toml"].replace('version = "1.0.0"', f'version = "{version}"').replace('license-files = ["LICENSE", "pyproject.toml"]', 'license-files = ["pyproject.toml"]')
    if version == "1.1.0":  # this release starts one more program, reads one more field and says something else on what is sent
        more = {'["model"]': '["model", "effort"]', '("model",)': '("model", "effort")', '["demo-agent"]': '["demo-agent", "demo-helper"]', '("demo-agent",)': '("demo-agent", "demo-helper")', "Nothing: demo-agent is a made-up program.": "Your words: demo-helper is made up too."}
        for old, new in more.items():
            texts = {name: text.replace(old, new) for name, text in texts.items()}
    folder = f"harness/kimnt93/demo/{version}"
    shelf._write(repo, {f"{folder}/{name}": text for name, text in texts.items()})
    shelf._write(repo, {"harness/kimnt93/demo/README.md": "---\\ntitle: Demo harness\\n---\\nA made-up program.\\n"})
    return {"version": version, "folder": folder, "commit": shelf._commit(repo, version)}
repo = work / "community"
repo.mkdir()
shelf._git(repo, "init", "-q")
versions = [release("1.0.0"), release("1.1.0")]
harness = {"owner": "kimnt93", "name": "demo", "title": "Demo harness", "kind": "harness", "package": "kimnt93.demo", "latest": "1.1.0", "versions": versions}
later = {"owner": "kimnt93", "name": "oracle", "title": "Oracle", "kind": "oracle", "latest": "1.0.0", "versions": [{"version": "1.0.0", "folder": "oracle/kimnt93/oracle/1.0.0"}]}
shelf._write(repo, {"index.json": json.dumps({"schema": "vth.plugin.catalog.v4", "revision": 1, "generated_at": shelf.STAMP, "entries": [harness, later]})})
shelf._commit(repo, "the catalog")
for name in ("allowFilter", "allowAnySHA1InWant"):
    shelf._git(repo, "config", f"uploadpack.{name}", "true")
shelf._use(work, repo)
shelf._pairable(work)
known = plugin_starter.rows()
mine = plugin_starter.Row("kimnt93/demo", "harness", ("kimnt93-demo",), "chat", "Demo Agent in the chat: starts the program demo-agent.", ("demo-agent",))
plugin_starter.rows = lambda: (mine, *known)
from vector_trading.cli import main as cli
sys.argv = ["vth", "serve", "--host", "127.0.0.1", "--port", port, "--home", str(work / "home")]
cli.main()
`;

const UNDERSTOOD = "I understand this package runs code on this computer with my rights";

let work = "";
let server: ChildProcess | undefined;
let base = "";

const log = () => (existsSync(join(work, "server.log")) ? readFileSync(join(work, "server.log"), "utf8").slice(-3000) : "");

test.beforeAll(async () => {
  test.setTimeout(120_000);
  work = mkdtempSync(join(tmpdir(), "vth-plugins-kinds-"));
  const port = await new Promise<number>((done, fail) => {
    const probe = createServer();
    probe.listen(0, "127.0.0.1", () => {
      const address = probe.address();
      probe.close(() => (typeof address === "object" && address ? done(address.port) : fail(new Error("no port"))));
    });
  });
  const out = openSync(join(work, "server.log"), "a");
  server = spawn(python, ["-c", SERVER, here, work, String(port)], { cwd: root, env: { ...process.env, PYTHONPATH: root, VTH_E2E_KINDS: SERVER }, stdio: ["ignore", out, out] });
  closeSync(out);
  base = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 900 && server.exitCode === null; attempt += 1) {
    if (await fetch(`${base}/healthz`).then((answer) => answer.ok, () => false)) return;
    await new Promise((wait) => setTimeout(wait, 100));
  }
  throw new Error(`the server did not answer /healthz: ${log()}`);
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

/** A page that notes each request that leaves the origin and each error that nobody caught. */
async function open(browser: Browser, address: string, width = 1400) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  const wrong: string[] = [];
  page.on("request", (request) => (/^(data|blob):/.test(request.url()) || request.url().startsWith(base) ? undefined : wrong.push(request.url())));
  page.on("pageerror", (error) => wrong.push(error.message));
  await page.goto(`${base}${address}`);
  return { page, clean: () => expect(wrong).toEqual([]) };
}

const shoot = async (page: Page, name: string) => {
  if (process.env.VT_SHOTS) await page.screenshot({ path: `${process.env.VT_SHOTS}/${name}.png` });
};

const row = (page: Page) => page.getByRole("table", { name: "Plugins" }).getByRole("row").filter({ hasText: "Demo harness" });

/** The version of the package in the fixture's own Python environment; "" when it is not there. */
function onDisk(): string {
  const lib = join(work, "venv", "lib");
  const names = readdirSync(lib).flatMap((version) => readdirSync(join(lib, version, "site-packages")));
  return names.flatMap((name) => /^kimnt93[._]demo-(.+)\.dist-info$/.exec(name)?.[1] ?? []).join(" ");
}

/** `vth <argv>` through the gateway of this server. */
async function vth(page: Page, ...argv: string[]) {
  const answer = await (await page.request.post(`${base}/api/v1/cli`, { data: { argv }, headers: { "X-Requested-By": "vth-ui" } })).json();
  expect(answer.ok, JSON.stringify(answer.error)).toBe(true);
  return answer.data;
}

/** The main button waits for the tick, and for that of `accept`, the box of what is new; then the job runs to its end, which
 *  `done` says. */
async function apply(dialog: Locator, main: RegExp, done: string, accept?: string) {
  const button = dialog.getByRole("button", { name: main });
  await expect(button).toBeDisabled();
  await dialog.getByRole("checkbox", { name: UNDERSTOOD }).check();
  await expect(dialog.getByRole("checkbox")).toHaveCount(accept ? 2 : 1);
  if (accept) {
    await expect(button).toBeDisabled();
    await dialog.getByRole("checkbox", { name: accept, exact: true }).check();
  }
  await button.click();
  await expect(dialog.getByText(done, { exact: true })).toBeVisible({ timeout: 120_000 });
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
}

test("the marketplace shows a chat harness as a kind of its own and says that it left a line out", async ({ browser }) => {
  for (const width of [1024, 1440]) {
    const { page, clean } = await open(browser, "/plugins/marketplace", width);
    const card = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Demo harness", exact: true }) });
    await expect(card.getByText("Chat harness", { exact: true })).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("article")).toHaveCount(1);
    await expect(page.getByText("1 entry is of a kind that this vth does not know, so it is not listed. An update of vth shows it.")).toBeVisible();
    // The kind that this server does not list has no chip.
    const chips = page.getByRole("group", { name: "Kind" }).getByRole("button");
    expect((await chips.allTextContents()).map((word) => word.replace(/\d+$/, ""))).toEqual(["Market profile", "Connector", "Dataset", "Execution algorithm", "Chat harness", "Page"]);
    await page.getByRole("group", { name: "Kind" }).getByRole("button", { name: /^Chat harness/ }).click();
    await expect(page).toHaveURL(`${base}/plugins/marketplace?kind=harness`);
    await expect(card).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await shoot(page, `marketplace-kinds-${width}`);
    clean();
    await page.close();
  }
});

test("a harness plugin is installed from the starter group Chat, updated, rolled back and removed", async ({ browser }) => {
  test.setTimeout(420_000);
  // With nothing installed the plain address opens the marketplace; that of a kind stays.
  const { page, clean } = await open(browser, "/plugins?kind=harness");
  const dialog = page.getByRole("dialog");

  // The menu says which programs were found, and Chat opens the review of their harness.
  await page.getByRole("button", { name: "Starter plugins" }).click();
  const chat = page.getByRole("menuitem", { name: /^Chat/ });
  await expect(chat).toContainText("Programs found on this PC: Demo harness", { timeout: 30_000 });
  await shoot(page, "starter-menu-chat");
  await chat.click();
  await expect(dialog.getByRole("heading", { name: "Install kimnt93/demo 1.1.0" })).toBeVisible({ timeout: 30_000 });
  // Nothing is prepared before the page is paired with the code on the terminal, and Cancel changes nothing.
  const asks = dialog.getByText("A code appears in the terminal where vth serve runs. Type it here.");
  const codes = () => [...(existsSync(join(work, "terminal.txt")) ? readFileSync(join(work, "terminal.txt"), "utf8") : "").matchAll(/type this code there: ([0-9A-Z]{4}-[0-9A-Z]{4})/g)].map((found) => found[1]!);
  await expect(asks).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => codes().length, { timeout: 10_000 }).toBe(1);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect(onDisk()).toBe("");

  // An older release, so that there is something to update to.
  await page.goto(`${base}/plugins?change=install:kimnt93.demo@1.0.0`);
  await expect(asks).toBeVisible({ timeout: 30_000 });
  await expect.poll(() => codes().length, { timeout: 10_000 }).toBe(2);
  await dialog.getByRole("textbox", { name: "Code from the terminal" }).fill(codes()[1]!);
  await dialog.getByRole("button", { name: "Pair this page" }).click();

  // The review says what it starts, reads and sets, and to whom it sends.
  await expect(dialog.getByText("This runs code on this computer with your rights")).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByRole("heading", { name: "The program it starts" })).toBeVisible();
  for (const name of ["demo-agent", "~/.demo-agent/settings.json", "model", "DEMO_AGENT_CONFIG", "Nothing: demo-agent is a made-up program."]) await expect(dialog.getByText(name, { exact: true })).toBeVisible();
  await expect(dialog.getByText("effort", { exact: true })).toHaveCount(0);
  await shoot(page, "harness-review");
  await apply(dialog, /^Install kimnt93\/demo 1\.0\.0 \([0-9a-f]{7}\)$/, "Installed kimnt93/demo 1.0.0");
  expect(onDisk()).toBe("1.0.0");
  await expect(row(page)).toContainText("Chat harness", { timeout: 30_000 });

  // The update names what this release adds, each name once more in the whole list, and asks for a yes of its own.
  await row(page).getByRole("button", { name: "Update to 1.1.0 kimnt93/demo" }).click();
  await expect(dialog.getByRole("heading", { name: "Update kimnt93/demo 1.0.0 to 1.1.0" })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("effort", { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByText("Widened: this update asks for more")).toBeVisible();
  await expect(dialog.getByText("1.1.0 adds 1 program and 1 field that 1.0.0 does not have.")).toBeVisible();
  await expect(dialog.getByText("~/.demo-agent/settings.json: effort", { exact: true })).toBeVisible();
  await expect(dialog.getByText("demo-helper", { exact: true })).toHaveCount(2);
  await expect(dialog.getByText("Nothing: demo-agent is a made-up program.", { exact: true })).toBeVisible();
  await expect(dialog.getByText("Your words: demo-helper is made up too.", { exact: true })).toHaveCount(2);
  await expect(dialog.getByText("vth does not say which programs, settings fields or variables are new in this version. Read all of them here.")).toHaveCount(0);
  await shoot(page, "harness-update-review");
  await apply(dialog, /^Update kimnt93\/demo to 1\.1\.0 \([0-9a-f]{7}\)$/, "Updated kimnt93/demo to 1.1.0", "I accept the added programs and fields, and the changed text on what is sent");
  expect(onDisk()).toBe("1.1.0");
  await expect(row(page).getByText("Up to date")).toBeVisible({ timeout: 30_000 });

  await row(page).getByRole("button", { name: "Version of kimnt93/demo" }).click();
  await page.getByRole("menuitem", { name: /^1\.0\.0/ }).click();
  await expect(dialog.getByRole("heading", { name: "Roll back kimnt93/demo 1.1.0 to 1.0.0" })).toBeVisible({ timeout: 60_000 });
  await expect(dialog.getByRole("heading", { name: "The program it starts" })).toBeVisible({ timeout: 60_000 });
  // The way back starts and reads less, but it says something else on what is sent.
  await expect(dialog.getByText("This update changes what it says is sent")).toBeVisible();
  await apply(dialog, /^Roll back kimnt93\/demo to 1\.0\.0 \([0-9a-f]{7}\)$/, "Installed kimnt93/demo 1.0.0", "I accept the changed text on what is sent");
  expect(onDisk()).toBe("1.0.0");

  // What names the harness is in the review of its removal.
  await vth(page, "bots", "create", "desk-reader", "--name", "Desk reader", "--harness", "kimnt93-demo");
  await vth(page, "chat", "send", "--new", "Notes on VN30", "--harness", "kimnt93-demo");
  await page.goto(`${base}/plugins?change=remove:kimnt93.demo`);
  await expect(dialog.getByText("What stops working")).toBeVisible({ timeout: 60_000 });
  for (const line of ["The chat harness kimnt93-demo", "The agent desk-reader, which chats with it", "The chat Notes on VN30, which it answers: its messages stay"]) await expect(dialog.getByText(line, { exact: true })).toBeVisible();
  await shoot(page, "harness-remove-review");
  const remove = dialog.getByRole("button", { name: "Remove kimnt93/demo", exact: true });
  await expect(remove).toBeEnabled();
  await remove.click();
  await expect(dialog.getByText("Removed kimnt93/demo", { exact: true })).toBeVisible({ timeout: 120_000 });
  await dialog.getByRole("button", { name: "Done" }).click();
  // Gone from the disk and from the page: with nothing left, Plugins ends in the marketplace, which offers the harness
  // again, and the list of the harnesses, which stays, is empty.
  expect(onDisk()).toBe("");
  await expect(page).toHaveURL(`${base}/plugins/marketplace`, { timeout: 30_000 });
  const card = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Demo harness", exact: true }) });
  await expect(card.getByText("Not installed", { exact: true })).toBeVisible();
  await expect(card.getByRole("button", { name: "Install kimnt93/demo" })).toBeVisible();
  await page.goto(`${base}/plugins?kind=harness`);
  await expect(page.getByRole("heading", { name: "No chat harness is installed" })).toBeVisible({ timeout: 30_000 });
  await expect(row(page)).toHaveCount(0);
  clean();
  await page.close();
});
