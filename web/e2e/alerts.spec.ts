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

test("a halted account shows on the bell and as a toast, lists in bold on /alerts, and Open reads it and goes to the account's address", async ({ page, request }) => {
  await page.goto("/");
  // The window has recorded its start: an old alert never pops up, and the bell has no count.
  await expect(bell(page, "Alerts, none unread")).toBeVisible();

  // Add a `fake` account as the accounts spec does, from the sidebar so that the window, and its mark, stay.
  const nav = page.getByRole("navigation", { name: /Main navigation|Điều hướng chính/ });
  await nav.getByRole("link", { name: "Live", exact: true }).click();
  await page.getByRole("navigation", { name: "Live views" }).getByRole("link", { name: "Accounts", exact: true }).click();
  // Add account opens the venue form of /live/connectors (UX-08f), still in the same window.
  await page.getByRole("button", { name: "Add account", exact: true }).first().click();
  const dialog = page.getByRole("dialog");
  // The dialog takes the focus as it opens, which closes a list opened in that instant: open it again until it stays.
  const fake = page.getByRole("option", { name: /^Fake connector/ });
  await expect(async () => {
    if (!(await fake.isVisible())) await dialog.getByRole("button", { name: /^Venue/ }).click();
    await expect(fake).toBeVisible({ timeout: 2_000 });
  }).toPass();
  await fake.click();
  await dialog.getByLabel("Account name").fill("e2e-alerts");
  await dialog.getByLabel("API key").fill("fake-value");
  await dialog.getByLabel("API secret").fill("fake-value");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("dialog", { name: "Connection added" }).getByText(`${ACCOUNT} is connected`)).toBeVisible();
  await page.keyboard.press("Escape");

  // Halt it as another client would: through the command.
  const halted = await cli(request, ["connectors", "halt", ACCOUNT, "--reason", "halted by the e2e"]);
  expect(halted.ok()).toBeTruthy();

  // Within 20 s the bell shows 1 and a toast names the account.
  await expect(bell(page, /^Alerts, 1 unread/)).toBeVisible({ timeout: 20_000 });
  const toasts = page.getByRole("region", { name: "New alerts" });
  await expect(toasts).toContainText(ACCOUNT, { timeout: 20_000 });
  await expect(toasts).toContainText("halted by the e2e");
  await page.screenshot({ path: `${SHOTS}/bell-and-toast.png` });

  // Home's Unread alerts figure shows the same count.
  await nav.getByRole("link", { name: "Home", exact: true }).click();
  const figure = page.getByRole("list", { name: "Now" }).getByRole("button", { name: /^Unread alerts/ });
  await expect(figure).toContainText("1");
  await page.screenshot({ path: `${SHOTS}/home-figure.png` });

  // /alerts lists it with its message in bold and the word Unread beside its subject.
  await bell(page, /^Alerts, 1 unread/).click();
  await expect(page).toHaveURL(/\/alerts$/);
  const table = page.getByRole("table", { name: "Alerts" });
  const row = table.getByRole("row").filter({ hasText: `${ACCOUNT} halted` });
  await expect(row).toHaveCount(1);
  await expect(row.getByText(/halted by the e2e/)).toHaveAttribute("data-strong", "true");
  await expect(row.getByText("Unread")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/alerts-all.png` });

  // The Unread filter, in the toolbar's Filter menu, keeps it in the address.
  await page.getByRole("toolbar", { name: "Filter the alerts" }).getByRole("button", { name: /^Filter( \d+)?$/ }).click();
  await page.getByRole("menuitemcheckbox", { name: /^Unread/ }).click();
  await expect(page).toHaveURL(/filter=unread/);
  await page.screenshot({ path: `${SHOTS}/alerts-unread.png` });

  // Open its page, in the row's menu, reads it, the bell clears and the account opens.
  await row.getByRole("button", { name: /^Actions of / }).click();
  await page.getByRole("menuitem", { name: /^Open its page/ }).click();
  await expect(page).toHaveURL(/\/live\/accounts\?account=fake(%3A|:)e2e-alerts/);
  await expect(bell(page, "Alerts, none unread")).toBeVisible({ timeout: 20_000 });
  // The account center opens the account that the address names.
  await expect(page.getByText("Balances and positions")).toBeVisible();
  const counts = await (await cli(request, ["alerts", "list", "--limit", "0"])).json();
  expect(counts.data.unread).toBe(0);

  // A new alert is stored with today's address of the account; the address of an older one leads there too.
  const stored = (await (await cli(request, ["alerts", "list"])).json()).data.items as { subject: string; link: string }[];
  expect(stored.find((item) => item.subject === `${ACCOUNT} halted`)?.link).toBe(`/live/accounts?account=${ACCOUNT}`);
  await page.goto(`/connectors?account=${ACCOUNT}`);
  await expect(page).toHaveURL(/\/live\/accounts\?account=fake(%3A|:)e2e-alerts/);
  await expect(page.getByText("Balances and positions")).toBeVisible();

  // Selecting an alert shows its detail beside the list, in the address.
  await page.goto("/alerts");
  await page.getByText(`${ACCOUNT} halted`).first().click();
  await expect(page).toHaveURL(/\/alerts\?alert=al_\d+/);
  await expect(page.getByText(/^(Warning|Critical) alert al_\d+$/)).toBeVisible();
  await expect(page.getByText("halted by the e2e").first()).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/alert-detail.png` });
});
