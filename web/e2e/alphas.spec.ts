import { expect, test, type APIRequestContext } from "@playwright/test";

async function backtest(request: APIRequestContext, alpha: string, params: Record<string, number>) {
  const r = await request.post("/api/v1/backtests", { data: { alpha, dataset: "sample_panel", params } });
  const { job_id } = await r.json();
  for (let i = 0; i < 150; i++) {
    const j = await (await request.get(`/api/v1/jobs/${job_id}`)).json();
    if (j.state !== "queued" && j.state !== "running") return;
    await new Promise((res) => setTimeout(res, 200));
  }
}

test.beforeAll(async ({ request }) => {
  await request.post("/api/v1/datasets/sample", { data: {} });
  await request.post("/api/v1/alphas", { data: { name: "e2e_second", template: "momentum" } });
  await backtest(request, "sample_momentum", { lookback: 10 });
  await backtest(request, "e2e_second", { lookback: 20 });
});
test.afterAll(async ({ request }) => {
  await request.delete("/api/v1/alphas/e2e_second");
});

test("library: search, filter, tick into the pool, compare and open a dialog", async ({ page }) => {
  const row = (name: string) => page.locator("table.grid tbody tr").filter({ hasText: name });
  await page.goto("/alphas");
  await expect(row("e2e_second")).toBeVisible();
  await expect(row("sample_momentum")).toBeVisible();
  // search narrows the list and the count says so
  await page.getByLabel("Search", { exact: true }).fill("e2e_sec");
  await expect(row("sample_momentum")).toHaveCount(0);
  await expect(page.getByText(/1 of \d+ alphas/)).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  // a metric threshold nothing reaches leaves an empty state
  await page.getByLabel("Sharpe ≥").fill("99");
  await expect(page.getByText("No alpha matches the filters.")).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  // tick two alphas: the pool tab counts them
  // the address holds the pool, so the box follows it a moment after the click
  await page.getByLabel("Add e2e_second to the pool").click();
  await expect(page.getByLabel("Add e2e_second to the pool")).toBeChecked();
  await page.getByLabel("Add sample_momentum to the pool").click();
  await expect(page.getByLabel("Add sample_momentum to the pool")).toBeChecked();
  await expect(page.getByRole("tab", { name: /Pool \(2\)/ })).toBeVisible();
  await page.getByRole("button", { name: /Compare them/ }).click();
  await expect(page.locator(".heat")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Pool Sharpe")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Members" })).toBeVisible();
  await expect(page.locator("canvas").first()).toBeVisible();
  // a member opens its dialog from the pool
  await page.locator("section").filter({ hasText: "Members" }).getByText("e2e_second").first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Metrics of the latest successful backtest")).toBeVisible();
  await dialog.getByRole("tab", { name: /Runs/ }).click();
  await expect(dialog.getByRole("link", { name: /^r_/ }).first()).toBeVisible();
  await dialog.getByRole("tab", { name: "Parameters" }).click();
  await expect(dialog.getByRole("cell", { name: "lookback" })).toBeVisible();
  await dialog.getByRole("tab", { name: "Code" }).click();
  await expect(dialog.getByText("register_alpha").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "Clear the pool" }).click();
  await expect(page.getByText("The pool is empty.")).toBeVisible();
});

test("the theme switch sets light and dark and the menu collapses", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Light", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Dark", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: /Auto/ }).click();
  await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
  await page.getByRole("button", { name: "Collapse the menu" }).click();
  await expect(page.getByRole("button", { name: "Expand the menu" })).toBeVisible();
  await page.getByRole("button", { name: "Expand the menu" }).click();
});
