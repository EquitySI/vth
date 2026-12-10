import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Live trading against a real server and the bundled `fake` connector (no network, no money): Live lists the account,
 * Orders shows the order the ticket sent after its dry run, Positions loads, and Halt from the top bar halts it.
 * Start it as the other specs do: `VT_HOME=$(mktemp -d) vth serve --port 8123`.
 * Screenshots go to `test-results/trading/`.
 */

const SHOTS = "test-results/trading";
const KEY = "fake:e2e-live";

test.use({ viewport: { width: 1600, height: 900 } });

const remove = (request: Parameters<typeof cli>[0]) => cli(request, ["connectors", "remove", KEY, "--yes", "--json"]);

test.beforeAll(async ({ request }) => {
  await remove(request);
  const fields = JSON.stringify({ api_key: "fake-value", api_secret: "fake-value" });
  const added = await (
    await request.post("/api/v1/cli", { data: { argv: ["connectors", "add", "fake", "--account", "e2e-live", "--env", "sandbox", "--fields-file", "-", "--json"], stdin: fields } })
  ).json();
  expect(added.ok).toBe(true);
  expect((await (await cli(request, ["connectors", "auth", KEY, "--json"])).json()).ok).toBe(true);
  // The service's guard wants a cap and its currency before any order passes; this turns the account to status live.
  const enabled = await (await cli(request, ["connectors", "enable", KEY, "--max-order-value=1000", "--caps-currency=USDT", "--json"])).json();
  expect(enabled.ok).toBe(true);
});

test.afterAll(async ({ request }) => {
  await remove(request);
});

/** The account's row on Live. */
const rowOf = (page: Page) => page.getByRole("row").filter({ has: page.getByRole("rowheader", { name: new RegExp(`^${KEY}\\b`) }) });

/** Halt of the top bar: the one button of a single live account, else the menu of the accounts. */
async function haltFromTopBar(page: Page) {
  const single = page.getByRole("button", { name: `Halt ${KEY}` });
  if (await single.count()) {
    await single.first().click();
  } else {
    await page.getByRole("button", { name: "Halt an account" }).click();
    await page.getByRole("menuitem", { name: new RegExp(KEY) }).click();
  }
}

test("live trading: Live, an order from the ticket in Orders, Positions, and Halt from the top bar", async ({ page, request }) => {
  // Live lists the account with its money; a sandbox fake account is not real money.
  await page.goto("/trading");
  await expect(page).toHaveTitle(/^Live - Vector Trading$/);
  await expect(page.getByRole("heading", { level: 1, name: "Live" })).toBeVisible();
  const row = rowOf(page);
  await expect(row).toBeVisible();
  await expect(row.getByText("Trading")).toBeVisible();
  await expect(row.getByRole("button", { name: `Halt ${KEY}` })).toBeVisible();
  await expect(page.getByLabel("Totals of all accounts")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/live.png` });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: `${SHOTS}/live-dark.png` });
  await page.emulateMedia({ colorScheme: "light" });

  // The sidebar lists the views of Live trading in the order of Spec 16 section 13.1.
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await expect(nav.getByRole("link", { name: "Live", exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Orders" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Positions" })).toBeVisible();

  // An order from the ticket: a dry run first, then Send; nothing leaves the PC (the fake connector).
  await page.goto(`/connectors?account=${KEY}&ticket=1`);
  await expect(page.getByRole("heading", { name: "Order ticket" })).toBeVisible();
  await page.getByLabel("Symbol").fill("BTCUSDT");
  await page.getByLabel("Quantity").fill("0.001");
  await page.getByLabel("Limit price").fill("30000.00");
  await page.getByRole("button", { name: "Run dry run" }).click();
  await expect(page.getByText("Nothing was sent.")).toBeVisible();
  await page.getByRole("button", { name: "Submit order" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Send test order" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  // The dialog closes when Send is pressed, before the service has answered. Leaving the page now aborts the
  // request in flight, and Orders reads once on opening, so it could open before the order was recorded.
  await expect(page.getByText("Test order sent")).toBeVisible();

  // Orders shows that order's row, with its account and a state.
  await page.goto("/trading/orders");
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeVisible();
  const orders = page.getByRole("region", { name: "Orders" });
  const order = orders.getByRole("row").filter({ hasText: KEY }).first();
  await expect(order).toBeVisible();
  await expect(order).toContainText("BTCUSDT");
  await expect(order).toContainText("Buy");
  await page.screenshot({ path: `${SHOTS}/orders.png` });
  // The filters live in the address.
  await page.getByRole("radio", { name: "Filled" }).click();
  await expect(page).toHaveURL(/state=filled/);
  await page.getByRole("radio", { name: "All" }).click();

  // Positions loads: the account's block, with its positions or a line that it holds none.
  await page.goto("/trading/positions");
  await expect(page.getByRole("heading", { level: 1, name: "Positions" })).toBeVisible();
  await expect(page.getByRole("button", { name: KEY, exact: true })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Profit" })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/positions.png` });

  // Halt from the top bar: it asks first, then the PC halts the account and Live shows it.
  await page.goto("/trading");
  await expect(rowOf(page)).toBeVisible();
  await haltFromTopBar(page);
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: `Halt ${KEY}?` })).toBeVisible();
  await expect(sheet.getByText("New orders stop until someone resumes it on the PC.")).toBeVisible();
  await sheet.screenshot({ path: `${SHOTS}/halt-sheet.png` });
  await sheet.getByRole("button", { name: `Halt ${KEY}` }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText(`Halted: ${KEY}`)).toBeVisible();
  await expect(rowOf(page).getByText("Halted")).toBeVisible();
  await expect(rowOf(page).getByRole("button", { name: `Halt ${KEY}` })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/live-halted.png` });
  const shown = await (await cli(request, ["connectors", "accounts", "--json"])).json();
  expect(shown.data.accounts.find((a: { key: string }) => a.key === KEY).halted).toBe(true);
});
