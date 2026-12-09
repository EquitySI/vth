import { expect, test, type Page } from "@playwright/test";
import { cli, download } from "./cli";

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

async function chooseSynthetic(page: Page) {
  await page.goto("/datasets/download");
  await page.getByRole("button", { name: "Synthetic (offline)" }).click();
  await expect(page.getByText("ALPHA", { exact: true }).first()).toBeVisible();
}

test("Vietnam is offered first, with tradable and data-only markets marked", async ({ page }) => {
  await page.goto("/datasets/download");
  await expect(page.getByRole("button", { name: /Vietnam market/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^HOSE stocks/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^VN30 futures/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Indices \(data only\)/ })).toBeVisible();
  await expect(page.getByText("data only", { exact: true }).first()).toBeVisible();
  await shot(page, "download-vietnam");
});

test("download shows a progress bar with a percentage and ends with the dataset", async ({ page, request }) => {
  await chooseSynthetic(page);
  await page.getByRole("button", { name: /Select all shown/ }).click();
  await page.getByRole("checkbox", { name: /Keep it live/ }).uncheck(); // not live: a 1-minute backfill to today would be huge
  await page.locator("select").first().selectOption("1m"); // interval
  await page.locator('input[type="date"]').first().fill("2024-01-01");
  await page.locator('input[type="date"]').nth(1).fill("2024-02-15");
  await page.getByRole("button", { name: /^Download \d+ symbols/ }).click();
  const panel = page.getByLabel("download progress");
  await expect(panel).toBeVisible();
  await expect(panel.getByText("Downloading…")).toBeVisible();
  await expect(panel.getByText(/^\d+%$/).first()).toBeVisible();
  await shot(page, "download-progress");
  await expect(panel.getByText("Download complete")).toBeVisible({ timeout: 120_000 });
  await expect(panel.getByText("100%")).toBeVisible();
  await shot(page, "download-done");
  await cli(request, ["data", "delete", "synthetic_random-walk_1m"]);
});

test("jobs tray shows a running download on another page", async ({ page }) => {
  await chooseSynthetic(page);
  await page.getByRole("button", { name: /Select all shown/ }).click();
  await page.getByRole("checkbox", { name: /Keep it live/ }).uncheck();
  await page.locator("select").first().selectOption("1m");
  await page.locator('input[type="date"]').first().fill("2024-01-01");
  await page.locator('input[type="date"]').nth(1).fill("2024-03-01");
  await page.getByRole("button", { name: /^Download \d+ symbols/ }).click();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Runs" }).click();
  // The jobs of the browser are in the top bar's Jobs list.
  await page.getByRole("button", { name: /^Jobs/ }).click();
  await expect(page.getByText(/download synthetic/).first()).toBeVisible();
  await shot(page, "jobs-tray");
  await cli(page.request, ["data", "delete", "synthetic_random-walk_1m"]);
});

test("view data: query with a filter, stats, merge and save", async ({ page, request }) => {
  for (const [id, symbols] of [["e2e_a", ["ALPHA", "BRAVO"]], ["e2e_b", ["BRAVO", "CHARLIE"]]] as const) {
    await download(request, id, [...symbols]);
  }
  await page.goto("/datasets/e2e_a");
  await expect(page.getByText("304 rows", { exact: true })).toBeVisible();
  await expect(page.locator("table.grid tbody tr").first()).toBeVisible();
  // a filter: symbol in ALPHA
  await page.getByRole("button", { name: "Add filter" }).click();
  await page.locator("select").nth(1).selectOption("symbol");
  await page.locator("select").nth(2).selectOption("eq");
  await page.getByPlaceholder("value").fill("ALPHA");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.getByText(/152 rows/)).toBeVisible();
  await shot(page, "view-data");
  await page.getByRole("button", { name: "stats" }).click();
  await expect(page.getByText("No problems found.")).toBeVisible();
  await expect(page.getByText("Data quality")).toBeVisible();
  await shot(page, "view-stats");
  await page.getByRole("button", { name: "chart" }).click();
  await expect(page.locator("canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "merge" }).click();
  await page.getByLabel("e2e_b").check();
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByText(/456 rows/)).toBeVisible();
  await page.getByPlaceholder("save as…").fill("e2e_ab");
  await page.getByRole("button", { name: "Save as dataset" }).click();
  await expect(page.getByRole("link", { name: "e2e_ab" })).toBeVisible();
  await shot(page, "view-merge");
  for (const id of ["e2e_a", "e2e_b", "e2e_ab"]) await cli(request, ["data", "delete", id]);
});

test("a download is kept live: the feed runs, shows prices and can be stopped", async ({ page, request }) => {
    await cli(request, ["data", "delete", "synthetic_random-walk_1d"]);
  await chooseSynthetic(page);
  await page.getByRole("button", { name: /Select all shown/ }).click();
  await expect(page.getByRole("checkbox", { name: /Keep it live/ })).toBeChecked(); // live is the default
  const recent = new Date(Date.now() - 12 * 86400_000).toISOString().slice(0, 10);
  await page.locator('input[type="date"]').first().fill(recent);
  await page.locator('input[type="date"]').nth(1).fill(new Date(Date.now() - 3 * 86400_000).toISOString().slice(0, 10));
  await page.getByRole("button", { name: /^Download \d+ symbols/ }).click();
  const panel = page.getByLabel("download progress");
  await expect(panel.getByText("Realtime feed running")).toBeVisible({ timeout: 60_000 });
  // The running feed is a job: the top bar's Jobs list shows it.
  await page.getByRole("button", { name: /^Jobs/ }).click();
  await expect(page.getByRole("dialog", { name: /jobs/i }).getByText(/live/i).first()).toBeVisible();
  await page.keyboard.press("Escape");
  await shot(page, "live-running");
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Data" }).click();
  await expect(page.getByText("Live", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Open synthetic_random-walk_1d" }).click();
  await page.getByRole("button", { name: "live", exact: true }).click();
  await expect(page.locator("table.grid tbody tr").first()).toBeVisible({ timeout: 30_000 });
  await shot(page, "live-prices");
  await page.getByRole("button", { name: /^Live$/ }).click(); // stop
  await expect(page.getByRole("button", { name: /Go live/ })).toBeVisible();
    await cli(request, ["data", "delete", "synthetic_random-walk_1d"]);
});

test("compare & health: spread and flagged bars of two venue-named symbols", async ({ page, request }) => {
  await download(request, "e2e_cmp_a", ["ALPHA"]);
  await download(request, "e2e_cmp_b", ["BRAVO"]);
  const merged = await cli(request, ["data", "merge", "e2e_cmp_a", "e2e_cmp_b", "--rename", "e2e_cmp_a:ALPHA=BTC_BINANCE", "--rename", "e2e_cmp_b:BRAVO=BTC_HL", "--save-as", "e2e_venues"]);
  expect(merged.ok()).toBeTruthy();
  await page.goto("/datasets/e2e_venues");
  await page.getByRole("button", { name: "compare & health" }).click();
  await expect(page.getByLabel("Symbol A")).toHaveValue("BTC_BINANCE");
  await expect(page.getByLabel("Symbol B (reference)")).toHaveValue("BTC_HL");
  await page.getByLabel("Spike and wick threshold (%)").fill("2");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(page.getByText(/^Flagged bars: \d+$/)).toBeVisible();
  await expect(page.getByText("Shared bars", { exact: true })).toBeVisible();
  await expect(page.locator("canvas").first()).toBeVisible();
  await expect(page.getByText(/it was not known at that bar's time/)).toBeVisible();
  await shot(page, "compare-health");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("button", { name: "Compare", exact: true })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await shot(page, "compare-health-phone");
  for (const id of ["e2e_cmp_a", "e2e_cmp_b", "e2e_venues"]) await cli(request, ["data", "delete", id]);
});

const MARKET_IDS = ["binance_spot", "binance_perp", "bybit_spot", "bybit_perp", "okx_spot", "okx_perp", "dnse_stock", "dnse_futures"];

test("the list: example datasets and every broker market, a start dialog that is cancelled, Open, and /ohlcv", async ({ page, request }) => {
  // The server's web requests go to a closed port: the page itself must call only the server it came from.
  const outside: string[] = [];
  const origin = new URL(page.url() === "about:blank" ? (process.env.VT_E2E_URL ?? "http://127.0.0.1") : page.url()).origin;
  page.on("request", (call) => {
    if (/^https?:/.test(call.url()) && new URL(call.url()).origin !== origin) outside.push(call.url());
  });
  await download(request, "e2e_list", ["ALPHA", "BRAVO"]);

  await page.goto("/datasets");
  await expect(page.getByRole("heading", { level: 1, name: "Datasets" })).toBeVisible();
  const list = page.getByRole("region", { name: "Datasets" });
  await expect(list.getByText("sample_panel", { exact: true })).toBeVisible();
  await expect(list.getByText("e2e_list", { exact: true })).toBeVisible();
  // every broker market at 1m and at 1d has a row until it has a dataset
  for (const market of MARKET_IDS) {
    for (const bar of ["1m", "1d"]) await expect(list.getByText(`${market}_${bar}`, { exact: true })).toBeVisible();
  }
  const okx = list.getByRole("row").filter({ hasText: "okx_spot_1d" });
  await expect(okx.getByText("Not downloaded")).toBeVisible();
  await expect(okx.getByText("okx spot-usdt")).toBeVisible();
  await expect(okx.getByText("0 of 3")).toBeVisible();
  await shot(page, "datasets-list");

  // Download asks for the start; the test cancels it, so nothing is downloaded
  await okx.getByRole("button", { name: "Download okx_spot_1d" }).click();
  const dialog = page.getByRole("dialog", { name: "Download okx_spot_1d" });
  await expect(dialog.getByRole("textbox", { name: "From" })).toBeVisible();
  await shot(page, "datasets-start-dialog");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(okx.getByText("Not downloaded")).toBeVisible();

  // a filter is in the address
  await page.getByRole("searchbox", { name: "Search datasets" }).fill("e2e_list");
  await expect(page).toHaveURL(/\/datasets\?q=e2e_list$/);
  await expect(list.getByText("okx_spot_1d")).toHaveCount(0);
  await page.getByRole("searchbox", { name: "Search datasets" }).fill("");

  // Open goes to the dataset
  await list.getByRole("button", { name: "Open e2e_list" }).click();
  await expect(page).toHaveURL(/\/datasets\/e2e_list$/);

  // the store's old address lands on the datasets that are downloaded
  await page.goto("/ohlcv");
  await expect(page).toHaveURL(/\/datasets\?state=downloaded$/);
  await expect(page.getByRole("region", { name: "Datasets" }).getByText("e2e_list", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Datasets" }).getByText("okx_spot_1d")).toHaveCount(0);

  expect(outside).toEqual([]);
  await cli(request, ["data", "delete", "e2e_list"]);
});

test("a market row's list file is read: the symbols its dataset lacks are counted from the list", async ({ request }) => {
  const markets = await cli(request, ["data", "list", "--all"]);
  expect(markets.ok()).toBeTruthy();
  const items = (await markets.json()).data.items as { id: string; state: string; listed: string[] }[];
  for (const market of MARKET_IDS) {
    const row = items.find((item) => item.id === `${market}_1d`);
    expect(row?.state).toBe("not_downloaded");
    expect(row?.listed.length).toBeGreaterThan(0);
  }
});
