import { expect, test, type Page } from "@playwright/test";
import { cli, download } from "./cli";

// `make web-e2e` seeds this bot with the fake claude harness; its dock narrows the page.
const BOT = process.env.VT_E2E_BOT ?? "analyst-e2e";

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

async function chooseSynthetic(page: Page) {
  await page.goto("/research/datasets/download");
  await page.getByRole("button", { name: "Synthetic (offline)" }).click();
  await expect(page.getByText("ALPHA", { exact: true }).first()).toBeVisible();
}

test("DNSE is offered first, with tradable and data-only markets marked", async ({ page }) => {
  await page.goto("/research/datasets/download");
  await expect(page.getByRole("button", { name: /DNSE/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^HOSE stocks/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^VN30 futures/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Indices \(data only\)/ })).toBeVisible();
  await expect(page.getByText("data only", { exact: true }).first()).toBeVisible();
  await shot(page, "download-dnse");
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
  await page.getByRole("navigation", { name: "Research views" }).getByRole("link", { name: "Runs", exact: true }).click();
  // The jobs of the browser are in the top bar's Jobs list.
  await page.getByRole("button", { name: /^Jobs/ }).click();
  await expect(page.getByText(/download synthetic/).first()).toBeVisible();
  await shot(page, "jobs-tray");
  await cli(page.request, ["data", "delete", "synthetic_random-walk_1m"]);
});

test("view data: query with a filter, stats, the chart, and a merged dataset", async ({ page, request }) => {
  for (const [id, symbols] of [["e2e_a", ["ALPHA", "BRAVO"]], ["e2e_b", ["BRAVO", "CHARLIE"]]] as const) {
    await download(request, id, [...symbols]);
  }
  await page.goto("/research/datasets/e2e_a");
  await expect(page.getByText(/^Rows 1 to 50 of 304\.$/)).toBeVisible();
  await expect(page.getByRole("table", { name: "Rows of the dataset" }).locator("tbody tr").first()).toBeVisible();
  // a filter: the symbols the address names
  await page.goto("/research/datasets/e2e_a?symbols=ALPHA");
  await expect(page.getByText(/^Rows 1 to 50 of 152 matching\.?/)).toBeVisible();
  // a filter on a column, from the form, lands in the address
  await page.getByRole("textbox", { name: "Value" }).fill("0");
  await page.getByRole("button", { name: "Add filter" }).click();
  await expect(page).toHaveURL(/filter=close:gt:0/);
  await shot(page, "view-data");
  // the statistics of the columns, and no problem found
  await expect(page.getByRole("table", { name: "Statistics per column" })).toBeVisible();
  await expect(page.getByText("Invalid", { exact: true })).toHaveCount(0);
  await shot(page, "view-stats");
  await page.goto("/research/datasets/e2e_a?view=chart");
  await expect(page.getByRole("img", { name: /price and volume from/ })).toBeVisible();
  // merging stays a command: the merged dataset opens on the page
  const merged = await cli(request, ["data", "merge", "e2e_a", "e2e_b", "--save-as", "e2e_ab"]);
  expect(merged.ok()).toBeTruthy();
  await page.goto("/research/datasets/e2e_ab");
  await expect(page.getByText(/^Rows 1 to 50 of 456\.$/)).toBeVisible();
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
  await page.getByRole("navigation", { name: "Research views" }).getByRole("link", { name: "Datasets", exact: true }).click();
  await expect(page.getByText("Live", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Open synthetic_random-walk_1d" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "synthetic_random-walk_1d" })).toBeVisible();
  await expect(page.getByText("Live", { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("table", { name: "Rows of the dataset" }).locator("tbody tr").first()).toBeVisible({ timeout: 30_000 });
  await shot(page, "live-prices");
  // the feed is a job: its Cancel in the Jobs list stops it
  await page.getByRole("button", { name: /^Jobs/ }).click();
  await page.getByRole("dialog", { name: /jobs/i }).getByRole("button", { name: /^(Cancel|Stop)/ }).first().click();
  await page.keyboard.press("Escape");
    await cli(request, ["data", "delete", "synthetic_random-walk_1d"]);
});

test("two venue-named symbols merged into one dataset: the page lists both", async ({ page, request }) => {
  await download(request, "e2e_cmp_a", ["ALPHA"]);
  await download(request, "e2e_cmp_b", ["BRAVO"]);
  const merged = await cli(request, ["data", "merge", "e2e_cmp_a", "e2e_cmp_b", "--rename", "e2e_cmp_a:ALPHA=BTC_BINANCE", "--rename", "e2e_cmp_b:BRAVO=BTC_HL", "--save-as", "e2e_venues"]);
  expect(merged.ok()).toBeTruthy();
  await page.goto("/research/datasets/e2e_venues");
  await expect(page.getByText(/^Holds 2 symbols: BTC_BINANCE, BTC_HL\.$/)).toBeVisible();
  await shot(page, "venue-named");
  // The narrowest PC window: below it the web is the app, where this page lands on Chat (SH-14).
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(page.getByRole("heading", { level: 1, name: "e2e_venues" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await shot(page, "venue-named-1024");
  for (const id of ["e2e_cmp_a", "e2e_cmp_b", "e2e_venues"]) await cli(request, ["data", "delete", id]);
});

const MARKET_IDS = ["binance_spot", "binance_perp", "dnse_stock", "dnse_futures"];

test("the list: example datasets and every broker market, a start dialog that is cancelled, Open, and /ohlcv", async ({ page, request }) => {
  // The server's web requests go to a closed port: the page itself must call only the server it came from.
  const outside: string[] = [];
  const origin = new URL(page.url() === "about:blank" ? (process.env.VT_E2E_URL ?? "http://127.0.0.1") : page.url()).origin;
  page.on("request", (call) => {
    if (/^https?:/.test(call.url()) && new URL(call.url()).origin !== origin) outside.push(call.url());
  });
  await download(request, "e2e_list", ["ALPHA", "BRAVO"]);
  // Wide, with the Agent Dock closed: every column of the list has room.
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 1700, height: 1000 });

  await page.goto("/research/datasets");
  await expect(page.getByRole("heading", { level: 1, name: "Datasets" })).toBeVisible();
  const list = page.getByRole("table", { name: "Datasets" });
  await expect(list.getByText("sample_panel", { exact: true })).toBeVisible();
  await expect(list.getByText("e2e_list", { exact: true })).toBeVisible();
  // every broker market at 1m and at 1d has a row until it has a dataset
  for (const market of MARKET_IDS) {
    for (const bar of ["1m", "1d"]) await expect(list.getByText(`${market}_${bar}`, { exact: true })).toBeVisible();
  }
  const binance = list.getByRole("row").filter({ hasText: "binance_spot_1d" });
  await expect(binance.getByText("Not downloaded")).toBeVisible();
  await expect(binance.getByText("binance spot-usdt")).toBeVisible();
  await expect(binance.getByText("0 of 3")).toBeVisible();
  await shot(page, "datasets-list");

  // Download opens the download form with the dataset picked; Check reads this machine only, and nothing is started
  await binance.getByRole("button", { name: "Actions of binance_spot_1d" }).click();
  await page.getByRole("menuitem", { name: "Download", exact: true }).click();
  await expect(page).toHaveURL(/\/datasets\/download\?dataset=binance_spot_1d$/);
  await expect(page.getByText("3 symbols of the list, 3 missing")).toBeVisible();
  await expect(page.getByRole("button", { name: "Start" })).toBeDisabled();
  await page.getByRole("button", { name: "Check" }).click();
  await expect(page.getByText("3 symbols, all of the list")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Start" })).toBeEnabled();
  await shot(page, "download-check");
  await page.getByRole("button", { name: "Datasets", exact: true }).click();
  await expect(binance.getByText("Not downloaded")).toBeVisible();

  // a filter is in the address
  await page.getByRole("searchbox", { name: "Search datasets" }).fill("e2e_list");
  await expect(page).toHaveURL(/\/datasets\?q=e2e_list$/);
  await expect(list.getByText("binance_spot_1d")).toHaveCount(0);
  await page.getByRole("searchbox", { name: "Search datasets" }).fill("");

  // Open goes to the dataset
  await list.getByRole("button", { name: "Open e2e_list" }).click();
  await expect(page).toHaveURL(/\/datasets\/e2e_list$/);

  // the store's old address lands on the datasets that are downloaded
  await page.goto("/ohlcv");
  await expect(page).toHaveURL(/\/datasets\?state=downloaded$/);
  await expect(page.getByRole("table", { name: "Datasets" }).getByText("e2e_list", { exact: true })).toBeVisible();
  await expect(page.getByRole("table", { name: "Datasets" }).getByText("binance_spot_1d")).toHaveCount(0);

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

/** The width of each market card of the picked source, and the width of the page's scroll area. */
async function cardWidths(page: Page): Promise<number[]> {
  const cards = page.getByTestId("market-cards").getByRole("button");
  await expect(cards.first()).toBeVisible();
  return cards.evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().width));
}

test("download source cards keep a readable width at 1400 px with the dock open (QA-04 BUG-15)", async ({ page }) => {
  await page.setViewportSize({ width: 1400, height: 900 });
  await page.goto("/research/datasets/download");
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: new RegExp(BOT.split("-")[0]!, "i") }).first().click();
  await page.goBack();
  const dock = page.getByTestId("bot-dock");
  await expect(dock.getByLabel("Message", { exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Synthetic (offline)" }).click();
  const widths = await cardWidths(page);
  expect(widths.length).toBeGreaterThanOrEqual(2);
  for (const width of widths) expect(width).toBeGreaterThanOrEqual(220);
  await shot(page, "download-cards-1400-dock");
});

// The narrowest PC window: below it the web is the app, where this page lands on Chat (SH-14).
test("download source cards at 1024 px are each at least 220 px wide, with no sideways scroll", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/research/datasets/download");
  await page.getByRole("button", { name: "Synthetic (offline)" }).click();
  const widths = await cardWidths(page);
  expect(widths.length).toBeGreaterThanOrEqual(2);
  for (const width of widths) expect(width).toBeGreaterThanOrEqual(220);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await shot(page, "download-cards-1024");
});

test("the list's source and filters, the Storage panel, and a dataset's explore bar with its candles", async ({ page, request }) => {
  // The Agent Dock, open by default and 560 px wide since UX-08j, narrows the list below the width that shows its Source.
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  await download(request, "e2e_explore", ["ALPHA", "BRAVO"]);

  // The filters are in the address; a vth dataset is Official.
  await page.goto("/research/datasets?state=downloaded");
  const list = page.getByRole("table", { name: "Datasets" });
  const row = list.getByRole("row").filter({ hasText: "e2e_explore" });
  await expect(row.getByText("Official", { exact: true })).toBeVisible();
  await expect(list.getByText("binance_spot_1d")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Filter 1$/ })).toBeVisible();
  await shot(page, "datasets-filtered");

  // The Storage panel opens in place, from `data cache status` and `config show`.
  await page.getByRole("button", { name: "Storage", exact: true }).click();
  await expect(page).toHaveURL(/panel=storage/);
  await expect(page.getByText("Budget per process", { exact: true })).toBeVisible();
  await shot(page, "datasets-storage");
  await page.getByRole("button", { name: "Close Storage" }).click();
  await expect(page).not.toHaveURL(/panel=storage/);

  // The explore bar: the symbols picked are the chart's tabs, and the bar counts the bars.
  await page.goto("/research/datasets/e2e_explore?view=chart&symbols=ALPHA,BRAVO");
  await expect(page.getByRole("img", { name: /^ALPHA price and volume from/ })).toBeVisible();
  await expect(page.getByText(/^\d[\d,]* bars$/)).toBeVisible();
  await expect(page.getByText("Bar 1d", { exact: true })).toBeVisible();
  await shot(page, "dataset-chart");
  await page.getByRole("tab", { name: "BRAVO" }).click();
  await expect(page.getByRole("img", { name: /^BRAVO price and volume from/ })).toBeVisible();
  // Table keeps the two symbols the bar picked.
  await page.getByRole("radio", { name: "Table" }).click();
  await expect(page).toHaveURL(/symbols=ALPHA(,|%2C)BRAVO/);
  await expect(page.getByText(/^Rows 1 to 50 of \d[\d,]* matching/)).toBeVisible();
  await page.getByRole("radio", { name: "SQL" }).click();
  await expect(page.getByText("A query reads the whole dataset: name the symbols and the days in its WHERE.")).toBeVisible();
  await shot(page, "dataset-sql");
  await cli(request, ["data", "delete", "e2e_explore"]);
});
