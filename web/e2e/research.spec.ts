import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// Research (UX-08e) on the real server of `make web-e2e`: its temporary home holds the sample dataset and
// `sample_momentum`. The summary with the period control (the shell's, at the end of the page's actions over the tabs),
// the run page with its three curves on one axis, the Optimize list and one optimization with its trials and the curves
// of its best five, and the period of Runs.

interface Listed {
  items: { id: string }[];
}

async function newest(request: APIRequestContext, kind: string): Promise<string> {
  const out = await (await cli(request, ["runs", "list", "--alpha", "sample_momentum", "--kind", kind, "--state", "succeeded", "--page-size", "1"])).json();
  expect(out.ok, JSON.stringify(out.error)).toBe(true);
  return (out.data as Listed).items[0]?.id ?? "";
}

/** The Optimize tab of an alpha folds its form under "Run optimize" once the alpha has optimizations: open it if closed. */
async function openTheForm(page: Page) {
  const toggle = page.getByRole("button", { name: "Run optimize" });
  await expect(toggle).toBeVisible({ timeout: 30_000 });
  if ((await toggle.getAttribute("aria-pressed")) !== "true") {
    await toggle.click();
  }
}

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample"]);
  const ran = await (await cli(request, ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "-P", "lookback=12"])).json();
  expect(ran.ok, JSON.stringify(ran.error)).toBe(true);
  const searched = await (await cli(request, ["optimize", "-a", "sample_momentum", "-d", "sample_panel", "--grid", "lookback=[5,10,15,20,25,30,40]"])).json();
  expect(searched.ok, JSON.stringify(searched.error)).toBe(true);
});

test("the summary counts the runs of the period, and the period control writes the period to the address", async ({ page }) => {
  await page.goto("/research/summary");
  const strip = page.getByRole("list", { name: "Research now" });
  await expect(strip).toBeVisible({ timeout: 30_000 });
  await expect(strip).toContainText(/Runs\s*[1-9]/);
  await expect(page.getByRole("button", { name: /Last 7 days/ })).toBeVisible();
  await page.getByRole("button", { name: /change the period/ }).click();
  const popup = page.getByRole("dialog", { name: "Period" });
  await popup.getByRole("button", { name: "Last 30 days" }).click();
  await expect(page).toHaveURL(/\/research\/summary\?period=30d$/);
  await expect(page.getByRole("button", { name: /Last 30 days/ })).toBeVisible();
  // The picker is the one at the end of the page's actions, over the tabs of Research, which keep the period.
  await expect(page.getByRole("button", { name: /change the period/ })).toHaveCount(1);
  const tabs = page.getByRole("navigation", { name: "Research views" });
  for (const name of ["Summary", "Alphas", "Runs", "Optimize", "Strategies"]) {
    await expect(tabs.getByRole("link", { name, exact: true })).toHaveAttribute("href", /period=30d/);
  }
  await expect(tabs.getByRole("link", { name: "Datasets", exact: true })).toHaveAttribute("href", "/research/datasets");

  // A custom range that ends before it starts is refused.
  await page.getByRole("button", { name: /change the period/ }).click();
  const again = page.getByRole("dialog", { name: "Period" });
  await again.getByRole("textbox", { name: "From" }).fill("2026-02-01");
  await again.getByRole("textbox", { name: "To" }).fill("2026-01-01");
  await expect(again.getByRole("button", { name: "Apply" })).toBeDisabled();
});

test("the run page draws cumulative return, drawdown and daily return on one axis, with no request panels", async ({ page, request }) => {
  const id = await newest(request, "backtest");
  expect(id).toBeTruthy();
  await page.goto(`/research/runs/${id}`);
  await expect(page.getByRole("group", { name: `Result of ${id}` })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("img", { name: /^Cumulative return/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("img", { name: /^Drawdown at each day's close/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /one bar for each trading day/ })).toBeVisible();
  const slider = page.getByRole("slider", { name: `Values of Run ${id}` });
  await slider.focus();
  await slider.press("End");
  await expect(page.getByRole("group", { name: "Picked point" })).toContainText("%");
  await expect(page.getByLabel("Request as sent to the engine")).toHaveCount(0);
  await expect(page.getByText("Assumptions", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Diagnostics", { exact: true })).toHaveCount(0);
});

test("the Optimize list shows an optimization with its best trial, and its page lists the trials and the curves of the best five", async ({ page, request }) => {
  const id = await newest(request, "optimization");
  expect(id).toBeTruthy();
  await page.goto("/research/optimize");
  const link = page.getByRole("button", { name: `${id}, open its trials` });
  await expect(link).toBeVisible({ timeout: 30_000 });
  const row = page.getByRole("row").filter({ has: link });
  // A narrow window keeps the columns of priority 1: the run, its alpha, its status and its best trial's test Sharpe ratio.
  await expect(row).toContainText("sample_momentum");
  await expect(row).toContainText("Finished");
  await expect(row).toContainText(/-?\d+\.\d\d/);
  // The period of Research is a chip of the bar; taking it off shows all time.
  await page.getByRole("button", { name: "Period: Last 7 days, remove filter" }).click();
  await expect(page).toHaveURL(/[?&]period=all/);
  await expect(link).toBeVisible({ timeout: 30_000 });
  await link.click();

  await expect(page).toHaveURL(new RegExp(`/research/optimize/${id}$`));
  await expect(page.getByText("Best of 7 trials")).toBeVisible({ timeout: 30_000 });
  const trials = page.getByRole("table", { name: "Trials" });
  await expect(trials).toBeVisible();
  await expect(trials.getByRole("row")).toHaveCount(8);
  await expect(trials).toContainText(`${id}#`);
  await expect(page.getByText("Curves of the best 5 trials")).toBeVisible();
  await expect(page.getByRole("img", { name: /^Cumulative return of the best 5 trials/ })).toBeVisible({ timeout: 30_000 });

  // Start again opens the Optimize tab of the alpha with these settings.
  await page.getByRole("button", { name: "Start again" }).click();
  await expect(page).toHaveURL(new RegExp(`/research/alphas/sample_momentum\\?tab=optimize&from=${id}$`));
  await expect(page.getByText(`The settings of optimization ${id}. Change any of them, then Start.`)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Start", exact: true })).toBeVisible();
});

test("New optimize asks for an alpha and opens its Optimize tab", async ({ page }) => {
  await page.goto("/research/optimize");
  await page.getByRole("button", { name: "New optimize" }).click();
  const dialog = page.getByRole("dialog", { name: "New optimize" });
  await expect(dialog).toBeVisible({ timeout: 30_000 });
  await dialog.getByRole("button", { name: "Open the settings" }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/[^/?]+\?tab=optimize$/);
  await openTheForm(page);
  await expect(page.getByRole("button", { name: "Start", exact: true })).toBeVisible({ timeout: 30_000 });
});

test("Runs says a period holds no run and widens it", async ({ page }) => {
  await page.goto("/research/runs?period=custom&from=2020-01-01&to=2020-01-31");
  await expect(page.getByText(/^No runs in the range/)).toBeVisible({ timeout: 30_000 });
  await page.goto("/research/runs");
  await expect(page.getByRole("table", { name: "Runs" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: /Last 7 days/ })).toBeVisible();
});
