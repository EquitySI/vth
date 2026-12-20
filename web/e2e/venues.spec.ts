import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * The venues of /live/connectors against a real server and the bundled `fake-otp` connector (no network, no money):
 * the venue list, a connection tested before it is saved (the test draft is removed), Save with the code step
 * (123456), the account's health from `connectors doctor`, and the export page kept at `?view=export`.
 */

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const NAME = "e2e-venue";
const KEY = `fake-otp:${NAME}`;

test.use({ viewport: { width: 1600, height: 900 } });

const accounts = async (request: APIRequestContext): Promise<string[]> => {
  const answer = await (await cli(request, ["connectors", "accounts", "--json"])).json();
  return (answer.data.accounts as { key: string }[]).map((account) => account.key).sort();
};

test.beforeAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", KEY, "--yes", "--json"]);
});

test.afterAll(async ({ request }) => {
  await cli(request, ["connectors", "remove", KEY, "--yes", "--json"]);
});

test("venues: the list, a test that keeps nothing, Save with the code, then the account's health", async ({ page, request }) => {
  await page.goto("/live/connectors");
  await expect(page.getByRole("heading", { level: 1, name: "Connectors" })).toBeVisible();
  const venues = page.getByRole("table", { name: "Venues" });
  await expect(venues.getByText("Fake OTP connector", { exact: true })).toBeVisible();
  await expect(venues.getByText("DNSE", { exact: true })).toBeVisible();
  await shot(page, "venues-list");

  const before = await accounts(request);
  await page.getByRole("button", { name: "Add connection", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: /^Venue/ }).click();
  await page.getByRole("option", { name: /^Fake OTP connector/ }).click();
  await dialog.getByLabel("Account name").fill(NAME);
  await dialog.getByLabel("API key").fill("fake-value");
  await dialog.getByLabel("API secret").fill("fake-value");
  await shot(page, "venues-add-form");

  // Test signs in once with `connectors test` and keeps nothing: no account is left behind, and no secret is in the address.
  await dialog.getByRole("button", { name: "Test", exact: true }).click();
  await expect(dialog.getByText("The test passed")).toBeVisible();
  await expect(dialog.getByText(/asks for a code/).first()).toBeVisible();
  expect(await accounts(request)).toEqual(before);
  expect(page.url()).not.toContain("fake-value");
  await shot(page, "venues-test-passed");

  // Save adds it and asks for the code; a wrong one is refused, 123456 connects it.
  await dialog.getByRole("button", { name: "Save" }).click();
  const confirm = page.getByRole("dialog", { name: `Confirm ${KEY}` });
  await expect(confirm.getByRole("textbox", { name: /^Code/ })).toBeVisible();
  await shot(page, "venues-code-step");
  await confirm.getByRole("textbox", { name: /^Code/ }).fill("000000");
  await confirm.getByRole("button", { name: "Verify" }).click();
  await expect(confirm.getByText("The code was not accepted")).toBeVisible();
  await confirm.getByRole("textbox", { name: /^Code/ }).fill("123456");
  await confirm.getByRole("button", { name: "Verify" }).click();
  const added = page.getByRole("dialog", { name: "Connection added" });
  await expect(added.getByText(`${KEY} is connected`)).toBeVisible();
  expect(await accounts(request)).toEqual([...before, KEY].sort());
  await shot(page, "venues-connected");

  // The account's health, from `connectors doctor`.
  await added.getByRole("button", { name: "Open account" }).click();
  await expect(page).toHaveURL(/\/live\/accounts\?account=fake-otp(:|%3A)e2e-venue/);
  await page.getByRole("button", { name: "Run health check" }).click();
  await expect(page.getByRole("table", { name: "Health checks" })).toBeVisible();
  await expect(page.getByText(/^Checked /).first()).toBeVisible();
  await shot(page, "account-health");
});

test("venues: the export page stays at ?view=export", async ({ page }) => {
  await page.goto("/live/connectors");
  await page.getByRole("radio", { name: "Export access" }).click();
  await expect(page).toHaveURL(/\/live\/connectors\?view=export$/);
  await expect(page.getByRole("heading", { level: 1, name: "Connections" })).toBeVisible();
  await page.getByRole("radio", { name: "Venues" }).click();
  await expect(page).toHaveURL(/\/live\/connectors$/);
});
