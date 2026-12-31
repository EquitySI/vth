import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * Live trading against a real server and the bundled `fake` connector (no network, no money): the Live summary lists the account,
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

/** The account's row in the Accounts card of the Live summary. */
const rowOf = (page: Page) =>
  page
    .getByRole("table", { name: "Accounts" })
    .getByRole("row")
    .filter({ has: page.getByRole("rowheader", { name: new RegExp(`^${KEY}\\b`) }) });

/** The page then has the account of this test alone: another spec may leave one that needs a sign-in, and a total over the
 * accounts needs every one of them. */
const onlyThisAccount = (page: Page) =>
  page.route("**/api/v1/cli", async (route) => {
    const { argv = [] } = (route.request().postDataJSON() ?? {}) as { argv?: string[] };
    if (argv[0] !== "connectors" || argv[1] !== "accounts") return route.fallback();
    const response = await route.fetch();
    const answer = await response.json();
    return route.fulfill({ response, json: { ...answer, data: { ...answer.data, accounts: answer.data.accounts.filter((a: { key: string }) => a.key === KEY) } } });
  });

/** Halt of the top bar: the one button of a single live account, else the menu of the accounts. The row of the account
 * has a Halt of its own, so the button is looked for in the top bar, once the bar has read the accounts. */
async function haltFromTopBar(page: Page) {
  const bar = page.getByRole("banner");
  const single = bar.getByRole("button", { name: `Halt ${KEY}` });
  const menu = bar.getByRole("button", { name: "Halt an account" });
  await expect(single.or(menu)).toBeVisible();
  if (await single.isVisible()) {
    await single.click();
  } else {
    await menu.click();
    await page.getByRole("menuitem", { name: new RegExp(KEY) }).click();
  }
}

test("live trading: Live, an order from the ticket in Orders, Positions, and Halt from the top bar", async ({ page, request }) => {
  await onlyThisAccount(page);
  // The Live summary: the strip, and the account in the Accounts card with its state and its Halt.
  await page.goto("/live");
  await expect(page).toHaveTitle(/^Live - Vector Trading$/);
  await expect(page.getByRole("heading", { level: 1, name: "Live" })).toBeVisible();
  const row = rowOf(page);
  await expect(row).toBeVisible();
  await expect(row.getByText("Trading enabled")).toBeVisible();
  await expect(row.getByRole("button", { name: `Halt ${KEY}` })).toBeVisible();
  await expect(page.getByRole("list", { name: "Live now" })).toBeVisible();
  // The test connector holds 0.5 BTCUSDT (30,000, mark 31,000) and 2 ETHUSDT (1,900, mark 2,000).
  await expect(page.getByRole("list", { name: "Live now" })).toContainText("Notional total: 19,500 USDT");
  const largest = page.getByRole("table", { name: "Largest positions" });
  await expect(largest.getByRole("cell", { name: "+500", exact: true })).toBeVisible();
  await expect(largest.getByRole("cell", { name: "+200", exact: true })).toBeVisible();
  // It held them when the day began: the day has no total, and says why. A narrow card leaves the Day P&L column out, so
  // the reason is read, not seen.
  await expect(row.getByText(/^It was already held when the day began, and the price of that moment is not known\. Trading day \d{4}-\d\d-\d\d, UTC$/)).toHaveCount(1);
  await expect(page.getByText("Not available yet")).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/live.png` });
  await page.emulateMedia({ colorScheme: "dark" });
  await page.screenshot({ path: `${SHOTS}/live-dark.png` });
  await page.emulateMedia({ colorScheme: "light" });

  // The left bar has Live; its views are the tabs of the section.
  await expect(page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Live", exact: true })).toBeVisible();
  const views = page.getByRole("navigation", { name: "Live views" });
  await expect(views.getByRole("link", { name: "Orders", exact: true })).toBeVisible();
  await expect(views.getByRole("link", { name: "Positions", exact: true })).toBeVisible();

  // An order from the ticket: a dry run first, then Send; nothing leaves the PC (the fake connector).
  await page.goto(`/live/accounts?account=${KEY}&ticket=1`);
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

  // Orders shows that order's row, with its account, and Filled and Target as numbers (Type drops first on a narrow table).
  await page.goto("/trading/orders");
  await expect(page.getByRole("heading", { level: 1, name: "Orders" })).toBeVisible();
  const orders = page.getByRole("table", { name: "Orders" });
  for (const header of ["Filled", "Target"]) await expect(orders.getByRole("columnheader", { name: new RegExp(`^${header}`) })).toBeVisible();
  const order = orders.getByRole("row").filter({ hasText: KEY }).first();
  await expect(order).toBeVisible();
  await expect(order).toContainText("BTCUSDT");
  await expect(order).toContainText("Buy");
  await page.screenshot({ path: `${SHOTS}/orders.png` });
  // The filters live in the address.
  await page.getByRole("button", { name: /^Filter( \d+)?$/ }).click();
  await page.getByRole("menuitemcheckbox", { name: /^Filled/ }).click();
  await expect(page).toHaveURL(/state=filled/);
  await page.keyboard.press("Escape");

  // Positions by account: the account's row, with its positions or none; by symbol from `connectors positions --by symbol`.
  await page.goto("/trading/positions");
  await expect(page.getByRole("heading", { level: 1, name: "Positions" })).toBeVisible();
  await expect(page.getByRole("button", { name: new RegExp(`^${KEY}, `) })).toBeVisible();
  await expect(page.getByText("Value 19,500 USDT · Unrealized P&L +700 USDT")).toBeVisible();
  const held = page.getByRole("table", { name: "Positions by account" });
  await expect(held.getByText("+500", { exact: true })).toBeVisible();
  await expect(held.getByText("+200", { exact: true })).toBeVisible();
  // The time of the mark shows when the mark is asked.
  await held.getByRole("button", { name: /^31,000/ }).hover();
  await expect(page.locator("[role=tooltip]")).toHaveText(/^Read at \d\d:\d\d:\d\d UTC$/);
  await page.screenshot({ path: `${SHOTS}/positions.png` });
  await page.getByRole("radio", { name: "By symbol" }).click();
  await expect(page.getByRole("table", { name: "Positions by symbol" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Positions by symbol" }).getByText("+500 USDT", { exact: true })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/positions-by-symbol.png` });

  // Halt from the top bar: it asks first, then the PC halts the account and the Live summary shows it.
  await page.goto("/live");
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
