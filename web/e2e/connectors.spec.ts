import { expect, test } from "@playwright/test";
import { cli } from "./cli";

/**
 * The connectors page against a real server and the bundled `fake` and `fake-otp` connectors.
 * Start it as the other specs do: `VT_HOME=$(mktemp -d) vth serve --port 8123`.
 * Screenshots of both wizards go to `test-results/connectors/`.
 */

const SHOTS = "test-results/connectors";

test.beforeAll(async ({ request }) => {
  for (const key of ["fake:e2e-one", "fake-otp:e2e-two", "fake:e2e-guard"]) await cli(request, ["connectors", "remove", key, "--yes", "--json"]);
});

test("the app names itself Vector Trading Harness and its command vth", async ({ page }) => {
  await page.goto("/connectors");
  await expect(page).toHaveTitle("Vector Trading Harness");
  await expect(page.getByRole("navigation").getByText("Vector Trading Harness", { exact: true })).toBeVisible();
  await expect(page.getByRole("banner").getByText("vth", { exact: true })).toBeVisible();
  await page.getByRole("navigation").screenshot({ path: `${SHOTS}/sidebar-brand.png` });
});

test("connectors: one-step and two-step wizards, dry run, and the live guard", async ({ page }) => {
  await page.goto("/connectors");
  await expect(page.getByRole("heading", { name: "Connectors", exact: true })).toBeVisible();
  const list = page.getByRole("list", { name: "Connectors" });
  await expect(list.getByRole("button", { name: /fake-otp/ })).toBeVisible();

  // fake: a single credentials step
  await list.getByRole("button", { name: /fake · v/ }).first().click();
  await page.getByRole("button", { name: "Add account" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/Step 1 of 1/)).toBeVisible();
  await dialog.getByLabel("Account name").fill("e2e-one");
  for (const input of await dialog.locator("input[name]").all()) await input.fill("fake-value");
  await dialog.screenshot({ path: `${SHOTS}/wizard-one-step.png` });
  await dialog.getByRole("button", { name: "Continue" }).click();
  await expect(dialog.getByRole("status")).toContainText("Authenticated");
  await dialog.getByRole("button", { name: "Close" }).click();

  // fake-otp: credentials, then a one-time code
  await list.getByRole("button", { name: /fake-otp/ }).click();
  await page.getByRole("button", { name: "Add account" }).click();
  const two = page.getByRole("dialog");
  await expect(two.getByText(/Step 1 of 2/)).toBeVisible();
  await two.getByLabel("Account name").fill("e2e-two");
  for (const input of await two.locator("input[name]").all()) await input.fill("fake-value");
  await two.getByRole("button", { name: "Continue" }).click();
  await expect(two.getByText(/Step 2 of 2/)).toBeVisible();
  const otp = two.locator("input[name=otp]");
  await expect(otp).toHaveAttribute("inputmode", "numeric");
  await expect(otp).toHaveAttribute("maxlength", "6");
  await expect(two.getByText("Use 123456 for the fake connector.")).toBeVisible();
  await otp.fill("000000");
  await two.getByRole("button", { name: "Verify" }).click();
  await expect(two.getByText(/one-time code .* was rejected/)).toBeVisible();
  await expect(two.getByText(/Step 2 of 2/)).toBeVisible();
  await two.screenshot({ path: `${SHOTS}/wizard-two-steps.png` });
  await otp.fill("123456");
  await two.getByRole("button", { name: "Verify" }).click();
  await expect(two.getByRole("status")).toContainText("Authenticated");
  await two.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("button", { name: "e2e-two ready" })).toBeVisible();

  // the fake account: snapshot, dry run, live guard
  await list.getByRole("button", { name: /fake · v/ }).click();
  await page.getByRole("button", { name: /e2e-one/ }).click();
  await expect(page.getByText("Buying power")).toBeVisible();
  await expect(page.getByRole("list", { name: "Doctor checks" })).toBeVisible();
  const ticket = page.getByRole("region", { name: "Order ticket" });
  await ticket.getByLabel("Symbol").selectOption({ index: 1 });
  await ticket.getByLabel("Quantity").fill("0.01");
  await ticket.getByLabel("Reference price").fill("1000");
  await ticket.getByRole("button", { name: "Dry run" }).click();
  await expect(ticket.getByText("would_submit: false")).toBeVisible(); // no cap yet

  // live submit is blocked until enable
  await expect(ticket.getByRole("button", { name: "Send live…" })).toBeDisabled();
  await page.getByRole("button", { name: "Enable live…" }).click();
  const enable = page.getByRole("dialog");
  await expect(enable.getByRole("button", { name: "Enable" })).toBeDisabled();
  await enable.getByLabel("Account name").fill("e2e-one");
  await enable.getByLabel("Max order value").fill("1000");
  await enable.getByRole("button", { name: "Enable" }).click();
  await expect(page.getByText("cap 1000")).toBeVisible();
  await ticket.getByRole("button", { name: "Dry run" }).click();
  await expect(ticket.getByText("would_submit: true")).toBeVisible();
  await ticket.getByRole("button", { name: "Send live…" }).click();
  const confirm = page.getByRole("dialog");
  await expect(confirm.getByRole("button", { name: "Send live" })).toBeDisabled();
  await confirm.getByLabel("Account name").fill("e2e-one");
  await confirm.getByRole("button", { name: "Send live" }).click();
  await expect(ticket.getByText("FILLED")).toBeVisible();
});

test("connectors: the server refuses a live submit without a cap", async ({ request }) => {
  const fields = JSON.stringify({ api_key: "k", api_secret: "s" });
  const added = await (await request.post("/api/v1/cli", { data: { argv: ["connectors", "add", "fake", "--account", "e2e-guard", "--env", "sandbox", "--fields-file", "-", "--json"], stdin: fields } })).json();
  expect(added.ok).toBe(true);
  await cli(request, ["connectors", "auth", "fake:e2e-guard", "--json"]);
  const order = JSON.stringify({ client_order_id: "e2e-guard", symbol: "BTCUSDT", side: "BUY", type: "MARKET", qty: "0.01" });
  const res = await (await request.post("/api/v1/cli", { data: { argv: ["connectors", "submit", "fake:e2e-guard", "--order", "-", "--live", "--reference-price", "100", "--json"], stdin: order } })).json();
  expect(res.ok).toBe(false);
  expect(JSON.stringify(res.error)).toContain("max_order_value");
});
