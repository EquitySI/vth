import { expect, test, type Page } from "@playwright/test";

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
  await request.delete("/api/v1/datasets/synthetic_random-walk_1m");
});

test("jobs tray shows a running download on another page", async ({ page }) => {
  await chooseSynthetic(page);
  await page.getByRole("button", { name: /Select all shown/ }).click();
  await page.getByRole("checkbox", { name: /Keep it live/ }).uncheck();
  await page.locator("select").first().selectOption("1m");
  await page.locator('input[type="date"]').first().fill("2024-01-01");
  await page.locator('input[type="date"]').nth(1).fill("2024-03-01");
  await page.getByRole("button", { name: /^Download \d+ symbols/ }).click();
  await page.getByRole("link", { name: "Runs" }).click();
  await expect(page.getByText("Jobs", { exact: true })).toBeVisible();
  await expect(page.getByText(/download synthetic/).first()).toBeVisible();
  await shot(page, "jobs-tray");
  await page.request.delete("/api/v1/datasets/synthetic_random-walk_1m").catch(() => undefined);
});

test("view data: query with a filter, stats, merge and save", async ({ page, request }) => {
  for (const [id, symbols] of [["e2e_a", ["ALPHA", "BRAVO"]], ["e2e_b", ["BRAVO", "CHARLIE"]]] as const) {
    const r = await request.post("/api/v1/downloads", { data: { source: "synthetic", market: "random-walk", symbols, interval: "1d", start: "2024-01-01", end: "2024-06-01", dataset_id: id, live: false } });
    const { job_id } = await r.json();
    for (let i = 0; i < 60; i++) {
      const j = await (await request.get(`/api/v1/jobs/${job_id}`)).json();
      if (j.state !== "queued" && j.state !== "running") break;
      await page.waitForTimeout(200);
    }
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
  for (const id of ["e2e_a", "e2e_b", "e2e_ab"]) await request.delete(`/api/v1/datasets/${id}`);
});

test("a download is kept live: the feed runs, shows prices and can be stopped", async ({ page, request }) => {
  await request.delete("/api/v1/datasets/synthetic_random-walk_1d/live");
  await request.delete("/api/v1/datasets/synthetic_random-walk_1d");
  await chooseSynthetic(page);
  await page.getByRole("button", { name: /Select all shown/ }).click();
  await expect(page.getByRole("checkbox", { name: /Keep it live/ })).toBeChecked(); // live is the default
  const recent = new Date(Date.now() - 12 * 86400_000).toISOString().slice(0, 10);
  await page.locator('input[type="date"]').first().fill(recent);
  await page.locator('input[type="date"]').nth(1).fill(new Date(Date.now() - 3 * 86400_000).toISOString().slice(0, 10));
  await page.getByRole("button", { name: /^Download \d+ symbols/ }).click();
  const panel = page.getByLabel("download progress");
  await expect(panel.getByText("Realtime feed running")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("● realtime feed")).toBeVisible();
  await shot(page, "live-running");
  await page.getByRole("link", { name: "Datasets" }).first().click();
  await expect(page.getByText("● live").first()).toBeVisible();
  await page.getByRole("link", { name: "synthetic_random-walk_1d", exact: true }).click();
  await page.getByRole("button", { name: "live", exact: true }).click();
  await expect(page.locator("table.grid tbody tr").first()).toBeVisible({ timeout: 30_000 });
  await shot(page, "live-prices");
  await page.getByRole("button", { name: /^Live$/ }).click(); // stop
  await expect(page.getByRole("button", { name: /Go live/ })).toBeVisible();
  await request.delete("/api/v1/datasets/synthetic_random-walk_1d/live");
  await request.delete("/api/v1/datasets/synthetic_random-walk_1d");
});
