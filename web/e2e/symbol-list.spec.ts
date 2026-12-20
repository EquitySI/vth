import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

// A broker market's symbol list (S-48, Spec 16 section 18.44) on a real server with a temporary home. The server's web requests go
// to a closed port, so no market can be ranked and no symbol looked up there: the home holds the list file of each broker market
// (`scripts/web_e2e.py`), and this file only keeps and removes the symbols those lists hold. It never adds a symbol a list does not
// hold, never resets a list and never searches the broker, since each of those reads the broker's public market data.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const listOf = async (request: Parameters<typeof cli>[0], market: string) => {
  const answer = await (await cli(request, ["data", "markets", "list"])).json();
  return (answer.data.items as { id: string; symbols: { symbol: string }[]; removed: string[]; changed: string | null }[]).find((item) => item.id === market);
};

test("the row menu of a market row opens its list, with the header, the values and the state of its datasets", async ({ page }) => {
  await page.goto("/research/datasets?q=dnse_futures_1d");
  const row = page.getByRole("row").filter({ hasText: "dnse_futures_1d" });
  await row.getByRole("button", { name: "Actions of dnse_futures_1d" }).click();
  await page.getByRole("menuitem", { name: "Open its symbol list" }).click();
  await expect(page).toHaveURL(/\/datasets\/lists\/dnse_futures$/);
  await expect(page.getByRole("heading", { name: "DNSE Futures symbols" })).toBeVisible();
  await expect(page.getByText(/Default, all 2\./)).toBeVisible();
  const table = page.getByRole("table", { name: "Symbols" });
  await expect(table.getByText("VN30F2512").first()).toBeVisible();
  // DNSE serves no traded value: a dash, never 0
  await expect(table.getByRole("row").filter({ hasText: "VN30F2512" }).getByText("-", { exact: true }).locator("visible=true").first()).toBeVisible();
  // neither dataset is downloaded in this home
  await expect(page.getByText("dnse_futures_1d: not downloaded")).toBeVisible();
  await expect(page.getByText("dnse_futures_1m: not downloaded")).toBeVisible();
  await expect(page.getByRole("button", { name: "Download dnse_futures_1d" })).toBeVisible();
  await shot(page, "symbol-list-default");
});

test("Reset to default is off at the default; on a changed list it asks first, and Keep my list sends nothing", async ({ page, request }) => {
  await page.goto("/research/datasets/lists/bybit_spot");
  await expect(page.getByRole("table", { name: "Symbols" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Reset to default" })).toBeDisabled();
  // Keeping two of its three symbols changes the list and reads no network.
  expect((await cli(request, ["data", "markets", "set", "bybit_spot", "BTCUSDT,ETHUSDT"])).ok()).toBeTruthy();
  const before = await listOf(request, "bybit_spot");
  await page.reload();
  await page.getByRole("button", { name: "Reset to default" }).click();
  const dialog = page.getByRole("dialog", { name: "Go back to the top 100?" });
  await expect(dialog.getByText(/Added symbols leave the list; their bars stay in the datasets\./)).toBeVisible();
  await shot(page, "symbol-list-reset-asks");
  await dialog.getByRole("button", { name: "Keep my list" }).click();
  await expect(dialog).toBeHidden();
  expect(await listOf(request, "bybit_spot")).toEqual(before);
  expect((await cli(request, ["data", "markets", "set", "bybit_spot", "BTCUSDT,ETHUSDT,SOLUSDT"])).ok()).toBeTruthy();
});

test("Remove takes a symbol off the list, the page shows it taken off, and `data markets list` shows it gone", async ({ page, request }) => {
  const before = await listOf(request, "binance_perp");
  expect(before?.symbols.map((entry) => entry.symbol)).toContain("SOLUSDT");
  await page.goto("/research/datasets/lists/binance_perp");
  const table = page.getByRole("table", { name: "Symbols" });
  await table.getByRole("row").filter({ hasText: "SOLUSDT" }).getByRole("checkbox").check();
  await page.getByRole("button", { name: "Remove 1" }).click();
  await expect(table.getByText("SOLUSDT")).toHaveCount(0);
  await expect(page.getByText(/Changed on /)).toBeVisible();
  await expect(page.getByText("Taken off the default list")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add back SOLUSDT" })).toBeVisible();
  await shot(page, "symbol-list-removed");
  const after = await listOf(request, "binance_perp");
  expect(after?.symbols.map((entry) => entry.symbol)).toEqual(["BTCUSDT", "ETHUSDT"]);
  expect(after?.removed).toEqual(["SOLUSDT"]);
  expect(after?.changed).not.toBeNull();
  // a reload shows the same list: it is the file's
  await page.reload();
  await expect(page.getByRole("table", { name: "Symbols" }).getByText("SOLUSDT")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add back SOLUSDT" })).toBeVisible();
});
