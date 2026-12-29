import { expect, test, type Page } from "@playwright/test";
import { cli, download } from "./cli";

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

/** Wide, with the Agent Dock closed: every column of the list has room. */
async function wide(page: Page) {
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.setViewportSize({ width: 1700, height: 1000 });
}

test("the download form opens on a dataset with a list, and a download that cannot reach its source says why", async ({ page }) => {
  await page.goto("/research/datasets/download");
  await expect(page.getByRole("heading", { level: 1, name: "Download data" })).toBeVisible();
  // The first dataset is picked, and its id is in the address; no form of a venue is left.
  // The first read of the list of a server that has just started takes a while.
  await expect(page).toHaveURL(/\/datasets\/download\?dataset=[a-z0-9_]+$/, { timeout: 60_000 });
  await expect(page.getByRole("radio", { name: "Symbols of a venue" })).toHaveCount(0);

  // A dataset no other test reads: its row says Failed from here on.
  await page.goto("/research/datasets/download?dataset=binance_perp_1m");
  await expect(page.getByText("No plugin adds this dataset. Its bars come from a data source plugin.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Symbol list: / })).toBeVisible();
  await page.getByRole("textbox", { name: "From" }).fill("2024-01-01");
  await page.getByRole("textbox", { name: "To" }).fill("2024-02-01");
  await page.getByRole("button", { name: "Check" }).click();
  await expect(page.getByText("Rows and size", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^At most \d[\d,]* rows$/)).toBeVisible();
  await expect(page.getByText("Range", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Start" }).click();
  await expect(page.getByText("Download job", { exact: true })).toBeVisible();
  await shot(page, "download-job");
  // The server's web requests go to a closed port: the job ends as failed, with the reason and what to do next.
  await expect(page.getByText("The download failed")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText("binance_perp_1m is as it was: nothing was written.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await page.getByRole("button", { name: "Change the form" }).click();
  await expect(page.getByRole("textbox", { name: "From" })).toHaveValue("2024-01-01");
  await shot(page, "download-failed");
});

test("an update started from the list shows its percent there and in the Jobs list of another page", async ({ page, request }) => {
  await wide(page);
  // One minute bars from two days of a past year: the update brings them to today, which takes a while.
  await download(request, "e2e_update", ["ALPHA", "BRAVO"], "1m", "2024-01-01", "2024-01-03");
  await page.goto("/research/datasets?q=e2e_update");
  const row = page.getByRole("table", { name: "Datasets" }).getByRole("row").filter({ hasText: "e2e_update" });
  await row.getByRole("button", { name: "Actions of e2e_update" }).click();
  await page.getByRole("menuitem", { name: "Update", exact: true }).click();
  await expect(row.getByText(/^Downloading/)).toBeVisible();
  await shot(page, "datasets-updating");
  await page.getByRole("navigation", { name: "Research views" }).getByRole("link", { name: "Runs", exact: true }).click();
  await page.getByRole("button", { name: /^Jobs/ }).click();
  const jobs = page.getByRole("dialog", { name: /jobs/i });
  await expect(jobs.getByText(/e2e_update/).first()).toBeVisible();
  await shot(page, "jobs-tray");
  const stop = jobs.getByRole("button", { name: /^(Cancel|Stop)/ }).first();
  if (await stop.isVisible()) await stop.click().catch(() => undefined);
  await page.keyboard.press("Escape");
  await expect.poll(async () => (await cli(request, ["data", "delete", "e2e_update"])).ok(), { timeout: 60_000 }).toBe(true);
});

test("a dataset another window downloads appears in the open list, marked New", async ({ page, request }) => {
  await wide(page);
  await page.goto("/research/datasets?q=e2e_other");
  await expect(page.getByText("No dataset matches")).toBeVisible();
  await expect(page.getByRole("button", { name: "Clear filters" }).first()).toBeVisible();
  await download(request, "e2e_other", ["ALPHA"]);
  const row = page.getByRole("table", { name: "Datasets" }).getByRole("row").filter({ hasText: "e2e_other" });
  await expect(row.getByText("New", { exact: true })).toBeVisible({ timeout: 40_000 });
  await shot(page, "datasets-new");
  await cli(request, ["data", "delete", "e2e_other"]);
});

test("Follow keeps a dataset current from the list, and is turned off there", async ({ page, request }) => {
  await wide(page);
  await download(request, "e2e_follow", ["ALPHA"]);
  await page.goto("/research/datasets?q=e2e_follow");
  const row = page.getByRole("table", { name: "Datasets" }).getByRole("row").filter({ hasText: "e2e_follow" });
  const follow = async () => {
    await row.getByRole("button", { name: "Actions of e2e_follow" }).click();
    await page.getByRole("menuitemcheckbox", { name: "Follow" }).click();
  };
  await follow();
  await expect(page.getByText(/^e2e_follow is followed: /)).toBeVisible({ timeout: 30_000 });
  await expect(row.getByText(/^(Following|Not updating)$/)).toBeVisible();
  await shot(page, "datasets-followed");
  await follow();
  await expect(page.getByText(/^e2e_follow is no longer followed\./)).toBeVisible({ timeout: 30_000 });
  await expect.poll(async () => (await cli(request, ["data", "delete", "e2e_follow"])).ok(), { timeout: 60_000 }).toBe(true);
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
  await wide(page);

  await page.goto("/research/datasets");
  await expect(page.getByRole("heading", { level: 1, name: "Data" })).toBeVisible();
  const list = page.getByRole("table", { name: "Datasets" });
  await expect(list.getByText("sample_panel", { exact: true })).toBeVisible();
  await expect(list.getByText("e2e_list", { exact: true })).toBeVisible();
  // every broker market at 1m and at 1d has a row until it has a dataset
  for (const market of MARKET_IDS) {
    for (const bar of ["1m", "1d"]) await expect(list.getByText(`${market}_${bar}`, { exact: true })).toBeVisible();
  }
  const binance = list.getByRole("row").filter({ hasText: "binance_spot_1d" });
  await expect(binance.getByText("Not downloaded")).toBeVisible();
  await expect(binance.getByText("OHLCV")).toBeVisible();
  for (const gone of ["Venue", "Memory"]) await expect(list.getByRole("columnheader", { name: gone })).toHaveCount(0);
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
