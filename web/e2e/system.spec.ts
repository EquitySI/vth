import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// Settings, Plugins and the Tutorial (UX-08m) on a real `vth serve` with a temporary home: the four Settings tabs in the
// address, the harness table read from `vth chat harnesses` and a switch that writes through `chat harnesses set` (put
// back after), the old Data address moved to Storage; the plugins page of JS plugins with the create-plugin panel, the
// marketplace, the old tab addresses and the tab of a plugin that is not installed; the bundled tutorial, which asks the
// server nothing. The harness has no network: the catalog loads from disk or says it did not load, either is a state.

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

  test("the old Data section opens the Storage panel of the datasets", async ({ page }) => {
    for (const address of ["/settings?tab=data", "/settings?section=data"]) {
      await page.goto(address);
      await expect(page).toHaveURL(/\/research\/datasets\?panel=storage$/);
    }
  });
});

test.describe("Plugins", () => {
  test("/plugins is the page of JS plugins, with the create-plugin panel in the address", async ({ page }) => {
    const sent = record(page);
    await page.goto("/plugins");
    await expect(page.getByRole("heading", { level: 1, name: "Plugins" })).toBeVisible();
    await expect(page.getByText("The plugins did not load").or(page.getByRole("region", { name: "Plugins" })).first()).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: `${SHOTS}/plugins-list.png` });
    await page.getByRole("button", { name: "New plugin" }).click();
    await expect(page).toHaveURL(/\/plugins\?create=1$/);
    const panel = page.getByRole("heading", { level: 2, name: "Create a plugin" });
    await expect(panel).toBeVisible();
    await expect(page.getByText("npm run build", { exact: true })).toBeVisible();
    await expect(page.getByText("vth plugins js-install your-name/my-plugin --path dist", { exact: true })).toBeVisible();
    await expect(page.getByText("No dynamic import", { exact: true })).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/plugins-create.png`, fullPage: true });
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await expect(page).toHaveURL(/\/plugins$/);
    await expect(panel).toHaveCount(0);
    // The page reads what it read before UX-08m: the catalog and the offers through its own API, nothing elsewhere.
    expect(sent.filter((line) => line.includes("://"))).toEqual([]);
  });

  test("the marketplace shows every entry, or why it did not load, and goes back to Plugins", async ({ page }) => {
    await page.goto("/plugins");
    await page.getByRole("button", { name: "Marketplace" }).click();
    await expect(page).toHaveURL(/\/plugins\/marketplace$/);
    await expect(page.getByRole("heading", { level: 1, name: "Marketplace" })).toBeVisible();
    await expect(page.getByText("The marketplace did not load").or(page.getByRole("list", { name: "Marketplace" })).or(page.getByText("The repository lists no entries")).first()).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: `${SHOTS}/marketplace.png` });
    await page.getByRole("button", { name: "Plugins" }).first().click();
    await expect(page).toHaveURL(/\/plugins$/);
  });

  test("the old tab addresses open the plugins page or the marketplace", async ({ page }) => {
    for (const [from, to] of [
      ["/plugins?tab=js", /\/plugins$/],
      ["/plugins?tab=python", /\/plugins\/marketplace\?kind=source,execution,connector$/],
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
    await expect(page).toHaveURL(/\/plugins$/);
  });
});

test.describe("Tutorial", () => {
  test("is bundled: its lessons, the glossary, search and Mark as read ask the server nothing", async ({ page }) => {
    await page.goto("/tutorial");
    await expect(page.getByRole("heading", { level: 1, name: "Tutorial" })).toBeVisible();
    // The tutorial draws its contents column, with what was read, from 700 px of room: at 1400 px the dock's 560 px
    // leaves it less, and the page shows its Contents menu instead. Closed, the dock gives the room back.
    await expect(page.getByRole("button", { name: "Contents" })).toBeVisible();
    await page.getByRole("button", { name: "Close the dock" }).click();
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
