import { expect, test, type APIRequestContext } from "@playwright/test";

async function download(request: APIRequestContext, id: string, symbols: string[]) {
  const r = await request.post("/api/v1/downloads", { data: { source: "synthetic", market: "random-walk", symbols, interval: "1d", start: "2024-01-01", end: "2024-06-01", dataset_id: id, live: false } });
  const { job_id } = await r.json();
  for (let i = 0; i < 100; i++) {
    const j = await (await request.get(`/api/v1/jobs/${job_id}`)).json();
    if (j.state !== "queued" && j.state !== "running") return;
    await new Promise((res) => setTimeout(res, 200));
  }
}

test("the OHLCV store: filter by market and symbol, chart, and save an aligned panel", async ({ page, request }) => {
  await download(request, "e2e_store", ["ALPHA", "BRAVO", "CHARLIE"]);
  await page.goto("/ohlcv");
  await expect(page.getByRole("heading", { name: "OHLCV store" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^random-walk/ })).toBeVisible(); // a market chip
  await page.getByRole("button", { name: /^random-walk/ }).click();
  await page.getByPlaceholder("Search symbol…").fill("alp");
  const series = page.locator("table.grid").first(); // the series list, above the bars
  await expect(series.getByRole("button", { name: "ALPHA", exact: true })).toBeVisible();
  await expect(series.getByRole("button", { name: "BRAVO", exact: true })).toHaveCount(0);
  await page.getByPlaceholder("Search symbol…").fill("");
  await page.getByRole("button", { name: "Tick all shown" }).click();
  await expect(page.locator("table.grid tbody tr").first()).toBeVisible();
  await page.getByRole("tab", { name: "Chart" }).click();
  await expect(page.locator("canvas").first()).toBeVisible();
  await page.getByRole("tab", { name: /panel for backtests/i }).click();
  await page.locator("select").nth(1).selectOption("BRAVO"); // the clock
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByText("clock", { exact: true })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "age_s" })).toBeVisible();
  await page.getByPlaceholder("save as…").fill("e2e_store_panel");
  await page.getByRole("button", { name: "Save as dataset" }).click();
  await expect(page.getByRole("link", { name: "e2e_store_panel" })).toBeVisible();
  await request.delete("/api/v1/datasets/e2e_store_panel");
  await request.delete("/api/v1/datasets/e2e_store");
  await request.post("/api/v1/ohlcv/delete", { data: { sources: ["synthetic"] } });
});
