import { expect, test } from "@playwright/test";
import { cli } from "./cli";

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: import("@playwright/test").Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample"]);
});

test("flow 1: open an alpha, run it, see the output, the metrics and the curves", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=code");
  // the saved file, read only, with its checks under it
  await expect(page.getByText("long_condition").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("radiogroup", { name: "Checks" }).getByRole("radio")).toHaveText([/^Problems/, "Validate", "Output"]);
  await shot(page, "studio-code");
  await page.getByRole("radiogroup", { name: "Checks" }).getByRole("radio", { name: "Output" }).click();
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByText(/Saved as run [0-9a-f]{16}\./)).toBeVisible({ timeout: 60_000 });
  // the run is the newest of Results
  await page.getByRole("tab", { name: "Results" }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/sample_momentum$/);
  await expect(page.getByRole("group", { name: "Latest result of sample_momentum" })).toContainText("%");
  await expect(page.getByRole("img", { name: /^Cumulative return/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("table", { name: "Runs of sample_momentum" }).getByText("New").first()).toBeVisible();
  await shot(page, "studio-result");
});

test("flow 2: Validate checks the alpha and says what it measured", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=code");
  await page.getByRole("toolbar", { name: "Code actions" }).getByRole("button", { name: "Validate" }).click();
  await expect(page.getByText("Validation passed")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/Measured lookback: \d+ bars/)).toBeVisible();
  await shot(page, "studio-validate");
});

test("data and runs pages render", async ({ page }) => {
  await page.goto("/research/datasets");
  await expect(page.getByText("sample_panel").first()).toBeVisible();
  await page.goto("/research/runs");
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  await page.goto("/research/profiles");
  await expect(page.getByText("binance_spot").first()).toBeVisible();
});

test("flow 3: optimize two parameters and read the ranked, held-out results", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=optimize");
  // Once the alpha has optimizations, the tab folds its form under "Run optimize".
  const toggle = page.getByRole("button", { name: "Run optimize" });
  await expect(toggle).toBeVisible({ timeout: 30_000 });
  if ((await toggle.getAttribute("aria-pressed")) !== "true") {
    await toggle.click();
  }
  const start = page.getByRole("button", { name: "Start", exact: true });
  await expect(start).toBeVisible({ timeout: 30_000 });
  // lookback: 5..15 step 5, ema_span: 20 and 40
  await page.getByRole("radiogroup", { name: "How to search lookback" }).getByRole("radio", { name: "Range" }).click();
  await page.getByLabel("lookback from", { exact: true }).fill("5");
  await page.getByLabel("lookback to", { exact: true }).fill("15");
  await page.getByLabel("lookback step", { exact: true }).fill("5");
  await page.getByRole("radiogroup", { name: "How to search ema_span" }).getByRole("radio", { name: "List" }).click();
  await page.getByLabel("Values of ema_span").fill("20, 40");
  await expect(page.getByText("6 combinations", { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(start).toBeEnabled({ timeout: 30_000 });
  await start.click();
  // the optimization opens under the list, in the Optimize tab of the alpha
  await expect(page.getByRole("button", { name: /^Open the page optimization / })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Rank correlation")).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("table", { name: "Trials" }).locator("tbody tr")).toHaveCount(6);
  await shot(page, "optimize-result");
});
