import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// Settings, Plugins and the Tutorial (UX-08m) on a real `vth serve` with a temporary home: the four Settings tabs in the
// address, the harness table read from `vth chat harnesses` with a switch and a default model that write through
// `chat harnesses set` (put back after), an open row that shows the program and its arguments read only with the command
// to copy while the gateway refuses `--path` and `--arg`, the old Data address moved to Storage; the plugins page of JS
// plugins with the create-plugin panel, the marketplace, the old tab addresses and the tab of a plugin that is not
// installed; the bundled tutorial, which asks the server nothing. The harness has no network: the catalog loads from disk or says it did not load, either is a state.

const SHOTS = "test-results/system";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      sessionStorage.setItem("seeded", "1");
    }
  });
});

interface Harness {
  name: string;
  enabled: boolean;
  detected: boolean;
  path: string | null;
  extra_args: string[];
  default_model: string | null;
}

async function harnesses(request: APIRequestContext): Promise<Harness[]> {
  const body = await (await cli(request, ["chat", "harnesses"])).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return (body.data as { items: Harness[] }).items;
}

const BASE = process.env.VT_E2E_URL ?? "http://127.0.0.1:8123";

/** Every request the page sends from now on, as `METHOD path argv`; one that leaves the server's origin keeps its whole
 * address (a picture drawn from a `blob:` or `data:` address of the page itself does not leave it). */
function record(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (request) => {
    const url = request.url();
    if (url.startsWith("data:") || url.startsWith(`blob:${BASE}/`)) return;
    const body = request.method() === "POST" ? ((request.postDataJSON() as { argv?: string[] } | null)?.argv ?? []).join(" ") : "";
    sent.push(`${request.method()} ${url.startsWith(`${BASE}/`) ? new URL(url).pathname : url} ${body}`.trim());
  });
  return sent;
}

const rowOf = (page: Page, name: string) => page.getByRole("row").filter({ has: page.getByText(name, { exact: true }) });

test.describe("Settings", () => {
  test("has the tabs General, Theme, Language and Harnesses, each in the address", async ({ page, request }) => {
    const version = ((await (await cli(request, ["version"])).json()).data as { version: string }).version;
    await page.goto("/settings");
    await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "General" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByText(`vth ${version}`, { exact: true })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/settings-general.png` });

    await page.getByRole("tab", { name: "Theme" }).click();
    await expect(page).toHaveURL(/\/settings\?tab=theme$/);
    await expect(page.getByRole("radiogroup", { name: "Theme" })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/settings-theme.png` });

    await page.getByRole("tab", { name: "Language" }).click();
    await expect(page).toHaveURL(/\/settings\?tab=language$/);
    await expect(page.getByRole("combobox", { name: "Language" })).toBeVisible();

    await page.getByRole("tab", { name: "Harnesses" }).click();
    await expect(page).toHaveURL(/\/settings\?tab=harnesses$/);
    await page.reload();
    await expect(page.getByRole("tab", { name: "Harnesses" })).toHaveAttribute("aria-selected", "true");
  });

  test("Harnesses lists what vth chat harnesses says, and a switch writes through chat harnesses set", async ({ page, request }) => {
    const before = await harnesses(request);
    const claude = before.find((one) => one.name === "claude");
    const codex = before.find((one) => one.name === "codex");
    expect(claude?.enabled).toBe(true);
    expect(codex?.enabled).toBe(false);
    const sent = record(page);
    try {
      await page.goto("/settings?tab=harnesses");
      await expect(rowOf(page, "claude").getByRole("switch", { name: "Enable claude" })).toBeChecked({ timeout: 30_000 });
      await expect(rowOf(page, "codex").getByRole("switch", { name: "Enable codex" })).not.toBeChecked();
      await page.screenshot({ path: `${SHOTS}/settings-harnesses.png` });

      await rowOf(page, "codex").getByRole("switch", { name: "Enable codex" }).click();
      await expect(rowOf(page, "codex").getByRole("switch", { name: "Enable codex" })).toBeChecked({ timeout: 30_000 });
      expect(sent).toContain("POST /api/v1/cli chat harnesses set codex --enable");
      await expect.poll(async () => (await harnesses(request)).find((one) => one.name === "codex")?.enabled).toBe(true);

      await rowOf(page, "codex").getByRole("switch", { name: "Enable codex" }).click();
      await expect(rowOf(page, "codex").getByRole("switch", { name: "Enable codex" })).not.toBeChecked({ timeout: 30_000 });
      await expect.poll(async () => (await harnesses(request)).find((one) => one.name === "codex")?.enabled).toBe(false);
    } finally {
      await cli(request, ["chat", "harnesses", "set", "codex", "--disable"]);
    }
  });

  test("the default model of a row writes through chat harnesses set --model, and the empty choice gives it back", async ({ page, request }) => {
    const before = (await harnesses(request)).find((one) => one.name === "claude");
    expect(before?.detected).toBe(true);
    // With no model stored, `chat harnesses` reports the one the harness uses by itself: the default of `chat models`.
    const models = (await (await cli(request, ["chat", "models", "claude"])).json()).data as { items: { id: string; is_default: boolean }[] };
    const own = models.items.find((item) => item.is_default)?.id ?? "";
    expect(own).not.toBe("sonnet");
    const sent = record(page);
    try {
      await page.goto("/settings?tab=harnesses");
      const model = rowOf(page, "claude").getByRole("combobox", { name: "Default model for claude" });
      await expect(model).toBeEnabled({ timeout: 30_000 });
      await model.click();
      await page.getByRole("option", { name: "sonnet", exact: true }).click();
      await expect.poll(async () => (await harnesses(request)).find((one) => one.name === "claude")?.default_model, { timeout: 30_000 }).toBe("sonnet");
      expect(sent).toContain("POST /api/v1/cli chat harnesses set claude --model sonnet");
      await expect(model).toContainText("sonnet");
      await page.screenshot({ path: `${SHOTS}/settings-harness-model.png` });

      await expect(model).toBeEnabled({ timeout: 30_000 });
      await model.click();
      await page.getByRole("option", { name: "The harness's own default" }).click();
      await expect.poll(async () => (await harnesses(request)).find((one) => one.name === "claude")?.default_model, { timeout: 30_000 }).toBe(own);
      expect(sent).toContain("POST /api/v1/cli chat harnesses set claude --model");
      await expect(model).toContainText(own || "The harness's own default");
      // Neither change touches the program or its arguments.
      expect(sent.filter((line) => line.includes("--path") || line.includes("--arg"))).toEqual([]);
    } finally {
      const stored = before?.default_model && before.default_model !== own ? before.default_model : "";
      await cli(request, ["chat", "harnesses", "set", "claude", "--model", stored]);
    }
  });

  test("an open row shows the program and its arguments read only with the command to copy; the gateway refuses --path and --arg", async ({ page, request, context }) => {
    const before = (await harnesses(request)).find((one) => one.name === "claude");
    const program = before?.path ?? "";
    expect(program).not.toBe("");
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const sent = record(page);
    await page.goto("/settings?tab=harnesses&harness=claude");
    const command = "vth chat harnesses set claude --path <path> --arg <argument>";
    await expect(page.getByLabel("Command to set claude", { exact: true })).toHaveText(command, { timeout: 30_000 });
    await expect(page.getByRole("definition").filter({ hasText: program })).toHaveText(program);
    await expect(page.getByRole("definition").filter({ hasText: /^None$/ })).toBeVisible();
    // Shown, never edited: the open row has no field for the program or its arguments.
    await expect(page.getByRole("textbox", { name: /program|path|argument/i })).toHaveCount(0);
    await page.screenshot({ path: `${SHOTS}/settings-harness-open.png` });

    await page.getByRole("button", { name: /^Copy.*Command to set claude/ }).click();
    await expect(page.getByRole("button", { name: /^Copied/ })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(command);
    expect(sent.filter((line) => line.includes("harnesses set"))).toEqual([]);

    // The page goes through the gateway, which refuses the two values that choose code to run (Spec 29 section 3 rule 5).
    for (const argv of [
      ["chat", "harnesses", "set", "claude", "--path", "/bin/true"],
      ["chat", "harnesses", "set", "claude", "--arg", "--danger"],
    ]) {
      const refused = await (await cli(request, argv)).json();
      expect(refused.ok, argv.join(" ")).toBe(false);
      expect(refused.error.code).toBe("CONFIG_ERROR");
    }
    const after = (await harnesses(request)).find((one) => one.name === "claude");
    expect([after?.path, after?.extra_args]).toEqual([before?.path, before?.extra_args]);
  });

  test("the old Data section opens the Storage panel of the datasets", async ({ page }) => {
    for (const address of ["/settings?tab=data", "/settings?section=data"]) {
      await page.goto(address);
      await expect(page).toHaveURL(/\/research\/datasets\?panel=storage$/);
    }
  });
});

test.describe("Plugins", () => {
  // The server has made-up packages (`SOURCE_PACKAGES` of scripts/web_e2e.py, and scripts/e2e_harness.py). These tests are about a PC with
  // nothing installed, so the real answers of `plugins list` and of the catalog reach the page without them.
  const standIns = ["equitysi.binance-market-data", "equitysi.dnse-market-data", "equitysi.claude-code", "equitysi.codex", "kimnt93.devin"];
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/v1/cli", async (route) => {
      const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
      if (argv.slice(0, 2).join(" ") !== "plugins list") return route.continue();
      const response = await route.fetch();
      const answer = (await response.json()) as { data: { items: { name: string }[] } };
      answer.data.items = answer.data.items.filter((item) => !standIns.includes(item.name));
      return route.fulfill({ response, json: answer });
    });
    await page.route(/\/api\/v1\/plugins\/catalog\?/, async (route) => {
      const response = await route.fetch();
      const answer = (await response.json()) as { entries: { id: string; installed: boolean }[] };
      for (const entry of answer.entries) if (standIns.includes(entry.id)) entry.installed = false;
      return route.fulfill({ response, json: answer });
    });
  });
  test.afterEach(async ({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));

  test("/plugins is the page of JS plugins, with the create-plugin panel in the address", async ({ page }) => {
    const sent = record(page);
    // Nothing is installed here, so the plain address opens the marketplace; one that asks for more keeps the list.
    await page.goto("/plugins?show=yanked");
    await expect(page.getByRole("heading", { level: 1, name: "Plugins" })).toBeVisible();
    await expect(page.getByText("The plugins did not load").or(page.getByText("No plugin is installed", { exact: true })).or(page.getByRole("region", { name: "Plugins" })).first()).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: `${SHOTS}/plugins-list.png` });
    await page.getByRole("button", { name: "New plugin" }).click();
    await expect(page).toHaveURL(/\/plugins\?create=1&show=yanked$/);
    const panel = page.getByRole("heading", { level: 2, name: "Create a plugin" });
    await expect(panel).toBeVisible();
    await expect(page.getByText("npm run build", { exact: true })).toBeVisible();
    await expect(page.getByText("vth plugins js-install your-login/my-page --path dist", { exact: true })).toBeVisible();
    await expect(page.getByText("No dynamic import", { exact: true })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/plugins-create.png`, fullPage: true });
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await expect(page).toHaveURL(/\/plugins\?show=yanked$/);
    await expect(panel).toHaveCount(0);
    // The page reads what it read before UX-08m: the catalog and the offers through its own API, nothing elsewhere.
    expect(sent.filter((line) => line.includes("://"))).toEqual([]);
  });

  test("Create a plugin has the template of each kind, and its kind in the address", async ({ page }) => {
    await page.goto("/plugins?create=1");
    const choice = page.getByRole("group", { name: "What will you create?" });
    await expect(choice.getByRole("radio")).toHaveCount(7);
    await expect(choice.getByRole("radio", { name: /^Page/ })).toBeChecked();
    await expect(page.getByText("make new TYPE=page OWNER=your-login SLUG=my-page", { exact: true })).toBeVisible();
    // The address holds the choice, so the button is on once the address changed: `check()` looks before that.
    await choice.getByRole("radio", { name: /^Connector/ }).click();
    await expect(page).toHaveURL(/\/plugins\?create=1&kind=connector$/);
    await expect(choice.getByRole("radio", { name: /^Connector/ })).toBeChecked();
    await page.reload();
    await expect(choice.getByRole("radio", { name: /^Connector/ })).toBeChecked();
    for (const line of ["make new TYPE=connector OWNER=your-login SLUG=my-connector", "make check TYPE=connector ENTRY=connector/your-login/my-connector"]) await expect(page.getByText(line, { exact: true })).toBeVisible();
    // The part on Vite is of a page.
    await expect(page.getByText("npm run build", { exact: true })).toHaveCount(0);
    await page.screenshot({ path: `${SHOTS}/plugins-create-connector.png`, fullPage: true });
  });

  test("the marketplace shows every entry, or why it did not load, and opens in place of an empty Plugins", async ({ page }) => {
    await page.goto("/plugins?show=yanked");
    await page.getByRole("button", { name: "Marketplace", exact: true }).click();
    await expect(page).toHaveURL(/\/plugins\/marketplace$/);
    await expect(page.getByRole("heading", { level: 1, name: "Marketplace" })).toBeVisible();
    await expect(page.getByText("The marketplace did not load").or(page.getByRole("list", { name: "Marketplace" })).or(page.getByText("The repository lists no entries")).first()).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: `${SHOTS}/marketplace.png` });
    await page.goto("/plugins");
    await expect(page).toHaveURL(/\/plugins\/marketplace$/);
  });

  test("the old tab addresses open the plugins page or the marketplace", async ({ page }) => {
    for (const [from, to] of [
      ["/plugins?tab=js", /\/plugins\/marketplace$/],
      ["/plugins?tab=python", /\/plugins\/marketplace\?kind=connector,dataset,execution$/],
      ["/plugins?tab=profile", /\/plugins\/marketplace\?kind=profile$/],
      ["/plugins?tab=all&tier=community", /\/plugins\/marketplace\?source=community$/],
    ] as const) {
      await page.goto(from);
      await expect(page).toHaveURL(to);
    }
  });

  test("the tab of a plugin that is not installed says how to check one, and leads back", async ({ page }) => {
    await page.goto("/plugins/someone/nothing");
    await expect(page.getByRole("heading", { name: "someone/nothing is not installed" })).toBeVisible({ timeout: 30_000 });
    await expect(page.getByText("vth plugins js-install someone/nothing --dry-run", { exact: true })).toBeVisible();
    await expect(page.locator("iframe")).toHaveCount(0);
    await page.screenshot({ path: `${SHOTS}/plugin-tab-not-installed.png` });
    await page.getByRole("button", { name: "Open Plugins" }).click();
    await expect(page).toHaveURL(/\/plugins\/marketplace$/);
  });
});

test.describe("Tutorial", () => {
  test("is bundled: its lessons, the glossary, search and Mark as read ask the server nothing", async ({ page }) => {
    await page.goto("/tutorial");
    await expect(page.getByRole("heading", { level: 1, name: "Tutorial" })).toBeVisible();
    // The tutorial draws its contents column, with what was read, from 700 px of room: the dock starts closed (SH-19),
    // so at 1400 px the column is there.
    await expect(page.getByText(/0 of 6 read · 0%/)).toBeVisible();
    await page.waitForLoadState("networkidle");
    const sent = record(page);

    await expect(page.getByRole("heading", { level: 2, name: /^1\. / })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/tutorial-lesson.png` });
    await page.getByRole("button", { name: "Mark as read" }).click();
    await expect(page.getByText(/1 of 6 read · 17%/)).toBeVisible();
    await page.getByRole("searchbox", { name: "Search the tutorial" }).fill("drawdown");
    await expect(page).toHaveURL(/q=drawdown/);
    await page.getByRole("searchbox", { name: "Search the tutorial" }).fill("");
    await page.goto("/tutorial?lesson=glossary");
    await expect(page.getByText(/66 terms/).first()).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/tutorial-glossary.png` });

    // Nothing the tutorial did reached the server's API or left the page's origin; the reload is the page itself.
    const asked = sent.filter((line) => /tutorial|lesson|glossary/i.test(line.split(" ").slice(2).join(" ")) || line.includes("://"));
    expect(asked).toEqual([]);
    expect(sent.filter((line) => line.startsWith("POST") && !line.startsWith("POST /api/v1/cli"))).toEqual([]);
    expect(sent.some((line) => /^GET \/api\/.*(tutorial|lesson|glossary)/.test(line))).toBe(false);

    // What was read stays on this device, and nothing else is kept.
    await page.reload();
    await expect(page.getByText(/1 of 6 read · 17%/)).toBeVisible();
    const kept = await page.evaluate(() => localStorage.getItem("vt-tutorial"));
    expect(JSON.parse(kept ?? "null")).toEqual({ read: [expect.any(String)] });
  });

  test("reads in Vietnamese with the quant terms kept", async ({ page }) => {
    await page.goto("/settings?tab=language");
    await page.getByRole("combobox", { name: "Language" }).click();
    await page.getByRole("option", { name: "Tiếng Việt" }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "vi");
    await page.goto("/tutorial?lesson=glossary&term=sharpe-ratio");
    await expect(page.getByRole("heading", { level: 1, name: "Hướng dẫn" })).toBeVisible();
    await expect(page.getByText("Sharpe ratio").first()).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/tutorial-vi.png` });
  });
});
