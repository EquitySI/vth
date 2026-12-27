import { expect, test } from "@playwright/test";
import { cli } from "./cli";

/**
 * The accounts screens against a real server and the bundled `fake` connector (no network, no money): the account
 * center, adding an account from the venue form, the account detail, the order ticket and the halt sheet.
 * Start it as the other specs do: `VT_HOME=$(mktemp -d) vth serve --port 8123`.
 * Screenshots go to `test-results/connectors/`.
 */

const SHOTS = "test-results/connectors";
const KEY = "fake:e2e-one";

// The detail and the ticket sit beside the list on a wide window.
test.use({ viewport: { width: 1600, height: 900 } });

test.beforeAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", KEY, "--yes", "--json"]);
});

test.afterAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", KEY, "--yes", "--json"]);
});

test("the app names itself Vector Trading Harness and its command vth", async ({ page }) => {
  await page.goto("/live/accounts");
  // The design's screens title the tab "<screen> - Vector Trading".
  await expect(page).toHaveTitle(/^Accounts - Vector Trading$/);
  await expect(page.getByRole("complementary", { name: "Sidebar" }).getByText("Vector Trading", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: /^System/ }).click();
  await expect(page.getByRole("menu", { name: "System" }).locator("xpath=..").getByText(/vth \d/).first()).toBeVisible();
});

test("accounts: add one, open it, dry run an order, go back from the confirmation, halt it", async ({ page, request }) => {
  await page.goto("/live/accounts");
  const venues = page.getByRole("table", { name: "Venues" });
  for (const venue of ["DNSE", "SSI", "Alpaca Markets", "Interactive Brokers", "Binance", "OKX", "Bybit", "Bitget", "Gate.io", "HTX"]) {
    await expect(venues.getByText(venue, { exact: true })).toBeVisible();
  }
  await page.screenshot({ path: `${SHOTS}/account-center.png` });

  // Add account opens the Add connection dialog over the accounts. The fields go to the service on stdin, never into the
  // address; Save signs in first (`connectors add --verify`).
  await page.getByRole("button", { name: "Add account", exact: true }).first().click();
  await expect(page).toHaveURL(/\/live\/accounts\?add=$/);
  await expect(page.getByRole("dialog", { name: "Add connection" })).toBeVisible();
  // The venue picker is tested in venues.spec.ts; the form of one venue has its address.
  await page.goto("/live/accounts?add=fake");
  const dialog = page.getByRole("dialog", { name: "Add a connection to Fake connector" });
  await dialog.getByLabel("Account name").fill("e2e-one");
  await dialog.getByLabel("API key").fill("fake-value");
  await dialog.getByLabel("API secret").fill("fake-value");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("dialog", { name: "Connection added" }).getByText(`${KEY} is connected`)).toBeVisible();
  expect(page.url()).not.toContain("fake-value");
  await page.keyboard.press("Escape");

  // The account's detail.
  await page.goto(`/live/accounts?account=${KEY}`);
  await expect(page.getByText("Balances and positions")).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/account-detail.png` });

  // The service's guard wants a cap and its currency before any order passes (a command, as on the PC).
  const enabled = await (await cli(request, ["connectors", "enable", KEY, "--max-order-value=1000", "--caps-currency=USDT", "--json"])).json();
  expect(enabled.ok).toBe(true);

  // The order ticket: Submit stays off until a dry run passed for exactly these values.
  await page.goto(`/live/accounts?account=${KEY}&ticket=1`);
  await expect(page.getByRole("heading", { name: "Order ticket" })).toBeVisible();
  const submit = page.getByRole("button", { name: "Submit order" });
  await expect(submit).toBeDisabled();
  await page.getByLabel("Symbol").fill("BTCUSDT");
  await page.getByLabel("Quantity").fill("0.001");
  await page.getByLabel("Limit price").fill("30000.00");
  await expect(submit).toBeDisabled();
  await page.getByRole("button", { name: "Run dry run" }).click();
  await expect(page.getByText("Nothing was sent.")).toBeVisible();
  await expect(submit).toBeEnabled();
  await page.screenshot({ path: `${SHOTS}/order-ticket.png` });

  // Changing a value drops the dry run; the confirmation can be left without sending anything.
  await page.getByLabel("Quantity").fill("0.002");
  await expect(submit).toBeDisabled();
  await page.getByRole("button", { name: "Run dry run" }).click();
  await expect(submit).toBeEnabled();
  await submit.click();
  const confirm = page.getByRole("dialog");
  await expect(confirm.getByRole("button", { name: "Send test order" })).toBeVisible();
  await confirm.getByRole("button", { name: "Go back" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const orders = await (await cli(request, ["connectors", "orders", KEY, "--open", "--json"])).json();
  expect(orders.data.open_orders).toEqual([]);

  // Halt it from the account detail.
  await page.goto(`/live/accounts?account=${KEY}`);
  await page.getByRole("button", { name: `Halt account ${KEY}` }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByRole("heading", { name: `Halt ${KEY}?` })).toBeVisible();
  await sheet.screenshot({ path: `${SHOTS}/halt-sheet.png` });
  await sheet.getByRole("button", { name: `Halt ${KEY}` }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("Halted").first()).toBeVisible();
  const shown = await (await cli(request, ["connectors", "accounts", "--json"])).json();
  expect(shown.data.accounts.find((a: { key: string }) => a.key === KEY).halted).toBe(true);
});

test("connectors: a venue whose plugin is not installed has an Install button, and nothing is installed without the review", async ({ page }) => {
  const applied: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/plugins/changes/apply")) applied.push(request.url());
  });
  await page.goto("/live/connectors");
  const okx = page.getByRole("table", { name: "Venues" }).getByRole("row").filter({ has: page.getByText("OKX", { exact: true }) });
  await expect(okx.getByRole("button", { name: "Install OKX" })).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/venue-install.png` });
  await okx.getByRole("button", { name: "Install OKX" }).click();
  expect(applied).toEqual([]);
});

test("accounts: the server refuses a live submit without a cap", async ({ request }) => {
  const key = "fake:e2e-guard";
  await cli(request, ["connectors", "remove", key, "--yes", "--json"]);
  const fields = JSON.stringify({ api_key: "k", api_secret: "s" });
  const added = await (await request.post("/api/v1/cli", { data: { argv: ["connectors", "add", "fake", "--account", "e2e-guard", "--env", "sandbox", "--fields-file", "-", "--json"], stdin: fields } })).json();
  expect(added.ok).toBe(true);
  await cli(request, ["connectors", "auth", key, "--json"]);
  const order = JSON.stringify({ client_order_id: "e2e-guard", symbol: "BTCUSDT", side: "BUY", type: "MARKET", qty: "0.01" });
  const res = await (await request.post("/api/v1/cli", { data: { argv: ["connectors", "submit", key, "--order", "-", "--live", "--reference-price", "100", "--json"], stdin: order } })).json();
  expect(res.ok).toBe(false);
  expect(JSON.stringify(res.error)).toContain("max_order_value");
  await cli(request, ["connectors", "remove", key, "--yes", "--json"]);
});
