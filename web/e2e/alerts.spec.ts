import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Alerts on the PC against a real server (Spec 16 sections 14.1 and 18.34): the bell in the top bar, the toast of a new
 * alert, the Alerts page, and Open. The server has a temporary home. A halted `fake` account raises an alert on the
 * server; the window reads the counts every 15 s, so each wait is 20 s at most. Screenshots go to `test-results/alerts/`.
 */

const SHOTS = "test-results/alerts";
const ACCOUNT = "fake:e2e-alerts";

test.use({ viewport: { width: 1600, height: 900 } });

const bell = (page: Page, name: string | RegExp) => page.getByRole("button", { name });

test.beforeAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", ACCOUNT, "--yes", "--json"]);
  // Start with nothing unread: what earlier specs raised is read.
  const counts = await (await cli(request, ["alerts", "list", "--limit", "0"])).json();
  const newest = counts?.data?.newest;
  if (typeof newest === "string") await cli(request, ["alerts", "read", newest, "--through"]);
});

test.afterAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", ACCOUNT, "--yes", "--json"]);
});

test("a halted account shows on the bell and as a toast, lists in bold on /alerts, and Open reads it and opens the account", async ({ page, request }) => {
  await page.goto("/");
  // The window has recorded its start: an old alert never pops up, and the bell has no count.
  await expect(bell(page, "Alerts, none unread")).toBeVisible();

  // Add a `fake` account as the connectors spec does, from the sidebar so that the window, and its mark, stay.
  await page.getByRole("navigation", { name: /Main navigation|Điều hướng chính/ }).getByRole("link", { name: "Accounts", exact: true }).click();
  const list = page.getByRole("list", { name: "Connectors" });
  await list.getByRole("button", { name: /fake · v/ }).first().click();
  await page.getByRole("button", { name: "Add account" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Account name").fill("e2e-alerts");
  for (const input of await dialog.locator("input[name]").all()) await input.fill("fake-value");
  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(dialog.getByRole("status")).toContainText("Authenticated");
  await dialog.getByRole("button", { name: "Close" }).click();

  // Halt it as another client would: through the command.
  const halted = await cli(request, ["connectors", "halt", ACCOUNT, "--reason", "halted by the e2e"]);
  expect(halted.ok()).toBeTruthy();

  // Within 20 s the bell shows 1 and a toast names the account.
  await expect(bell(page, /^Alerts, 1 unread/)).toBeVisible({ timeout: 20_000 });
  const toasts = page.getByRole("region", { name: "New alerts" });
  await expect(toasts).toContainText(ACCOUNT, { timeout: 20_000 });
  await expect(toasts).toContainText("halted by the e2e");
  await page.screenshot({ path: `${SHOTS}/bell-and-toast.png` });

  // /alerts lists it in bold, with the word Unread.
  await bell(page, /^Alerts, 1 unread/).click();
  await expect(page).toHaveURL(/\/alerts$/);
  const table = page.getByRole("table", { name: "Alerts" });
  const row = table.getByRole("row").filter({ hasText: `${ACCOUNT} halted` });
  await expect(row).toHaveCount(1);
  await expect(row.getByText(`${ACCOUNT} halted`)).toHaveAttribute("data-weight", "bold");
  await expect(row.getByText("Unread")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/alerts-all.png` });

  // The Unread filter keeps it in the address; selecting shows its detail beside the list.
  await page.getByRole("radio", { name: "Unread" }).click();
  await expect(page).toHaveURL(/filter=unread/);
  await page.screenshot({ path: `${SHOTS}/alerts-unread.png` });

  // Open reads it, the bell clears and the account opens.
  await row.getByRole("button", { name: `Open ${ACCOUNT} halted` }).click();
  await expect(page).toHaveURL(/\/connectors\?account=fake(%3A|:)e2e-alerts/);
  await expect(bell(page, "Alerts, none unread")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("heading", { name: /e2e-alerts/ }).first()).toBeVisible();
  const counts = await (await cli(request, ["alerts", "list", "--limit", "0"])).json();
  expect(counts.data.unread).toBe(0);
});
