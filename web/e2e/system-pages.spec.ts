import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The five system pages on a real `vth serve` with a temporary home: Profiles, Plugins, Connections and the Tutorial.
// (Setup is the desktop app's page and has no browser test.) Nothing here is a real account, venue or key: the export key
// is made by the page on this temporary home, and its secret is read only to check that it is shown once. It is never
// printed, logged or saved: every check on it is a boolean, so a failure cannot carry it into a report.

async function data<T>(request: APIRequestContext, argv: string[]): Promise<T> {
  const body = await (await cli(request, argv)).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

interface KeyRow {
  id: string;
  name: string;
  state: string;
}

const keys = async (request: APIRequestContext) => (await data<{ keys: KeyRow[] }>(request, ["export", "keys", "list"])).keys;

test("/profiles lists the built-in profiles and opens one", async ({ page }) => {
  await page.goto("/research/profiles");
  await expect(page.getByRole("heading", { level: 1, name: "Profiles" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Open the rules of binance_spot/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Open the rules of vn_stock_hose/ })).toBeVisible();
  await page.getByRole("button", { name: /Open the rules of binance_spot/ }).click();
  await expect(page).toHaveURL(/\/profiles\?profile=binance_spot/);
  const sheet = page.getByRole("region", { name: "Rules of binance_spot" });
  await expect(sheet).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Backtest with this profile" })).toBeVisible();
});

test("/research/profiles?profile= opens the profile of the address, and a profile can be checked from its text", async ({ page }) => {
  await page.goto("/research/profiles?profile=binance_spot");
  await expect(page.getByRole("region", { name: "Rules of binance_spot" })).toBeVisible();
  await page.getByRole("button", { name: "Check a profile" }).click();
  const check = page.getByRole("dialog", { name: "Check a profile" });
  await check.getByLabel("Profile (YAML)").fill("id: e2e_check\n");
  await check.getByRole("button", { name: "Validate" }).click();
  await expect(check.getByText(/The profile is invalid/)).toBeVisible();
});

test("/plugins shows the catalog, or why it did not load, with Refresh", async ({ page }) => {
  await page.goto("/plugins");
  await expect(page.getByRole("heading", { level: 1, name: "Plugins" })).toBeVisible();
  // The harness has no network, so the catalog is read from the last copy or does not load (plugins-oneclick.spec.ts
  // and plugins-catalog.spec.ts read a catalog on disk).
  await expect(page.getByText("The plugins did not load").or(page.getByRole("region", { name: "Plugins" }))).toBeVisible();
  await expect(page.getByRole("button", { name: "Refresh" })).toBeVisible();
});

test("/connections makes an export key, shows its secret once, lists it and revokes it", async ({ page, request }) => {
  const name = "e2e-feed";
  const revokeLeft = async () => {
    for (const key of await keys(request)) {
      if (key.name === name && key.state === "active") await cli(request, ["export", "keys", "revoke", key.id]);
    }
  };
  await revokeLeft();
  try {
    await page.goto("/connections");
    await expect(page.getByRole("heading", { level: 1, name: "Connections" })).toBeVisible();
    await page.getByRole("button", { name: "Create export key" }).first().click();
    const form = page.getByRole("dialog", { name: "Create an export key" });
    await form.getByLabel("Name").fill(name);
    await form.getByRole("button", { name: "Create key" }).click();

    // The secret is shown once, in the dialog of the new key.
    const shown = page.getByRole("dialog", { name: `Export key ${name}` });
    await expect(shown).toBeVisible();
    const secret = (await shown.locator("pre[aria-label='Export key']").textContent()) ?? "";
    expect(/^vtk_[A-Za-z0-9_-]{20,}$/.test(secret)).toBe(true);
    await expect(shown.getByText(/Shown once/)).toBeVisible();
    // Closing without copying asks first; going back keeps the key on screen.
    await shown.getByRole("button", { name: "Done" }).click();
    await expect(shown.getByText("You have not copied the key")).toBeVisible();
    await shown.getByRole("button", { name: "Go back" }).click();
    await shown.getByRole("button", { name: "Done" }).click();
    await shown.getByRole("button", { name: "Close without copying" }).click();
    await expect(shown).toHaveCount(0);

    // Gone from the page, the address, the storage and the list's answer.
    expect((await page.content()).includes(secret)).toBe(false);
    expect(page.url().includes(secret)).toBe(false);
    expect((await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).includes(secret)).toBe(false);
    expect(JSON.stringify(await keys(request)).includes(secret)).toBe(false);

    // The key is in the list, active, with the last four characters only.
    const row = page.getByRole("row").filter({ hasText: name });
    await expect(row).toBeVisible();
    await expect(row.getByText(`Ends in ${secret.slice(-4)}`)).toBeVisible();
    expect((await keys(request)).filter((key) => key.name === name && key.state === "active")).toHaveLength(1);

    // Revoke asks first, then the command ran: `export keys list` says so.
    await row.getByRole("button", { name: `Revoke ${name}` }).click();
    const ask = page.getByRole("dialog", { name: `Revoke ${name}?` });
    await expect(ask).toBeVisible();
    await ask.getByRole("button", { name: `Revoke ${name}` }).click();
    await expect(ask).toHaveCount(0);
    await expect.poll(async () => (await keys(request)).filter((key) => key.name === name).map((key) => key.state)).toEqual(["revoked"]);
    await expect(page.getByRole("row").filter({ hasText: name }).getByText("Revoked").first()).toBeVisible();
  } finally {
    await revokeLeft();
  }
});

test("/connections?tab= opens the Acting and Activity tabs", async ({ page }) => {
  await page.goto("/connections?tab=acting");
  await expect(page.getByText("A client only proposes. You confirm in a terminal.")).toBeVisible();
  await page.getByRole("tab", { name: /Activity/ }).click();
  await expect(page).toHaveURL(/tab=activity/);
  await expect(page.getByText("No acting calls yet")).toBeVisible();
});

async function stepsOf(page: Page) {
  await page.goto("/tutorial");
  await expect(page.getByRole("heading", { level: 1, name: "Tutorial" })).toBeVisible();
}

test("/tutorial walks its first step and keeps a tick on this device", async ({ page }) => {
  await stepsOf(page);
  await expect(page.getByRole("heading", { name: "1. Download data" })).toBeVisible();
  await expect(page.getByText("0 of 5 steps done")).toBeVisible();
  await page.getByRole("checkbox", { name: "I did step 1" }).check();
  await expect(page.getByText("1 of 5 steps done")).toBeVisible();
  await page.reload();
  await expect(page.getByText("1 of 5 steps done")).toBeVisible();
  await page.getByRole("button", { name: "Start over" }).click();
  await expect(page.getByText("0 of 5 steps done")).toBeVisible();
  await page.getByRole("button", { name: "Open Download data" }).click();
  await expect(page).toHaveURL(/\/datasets\/download/);
});
