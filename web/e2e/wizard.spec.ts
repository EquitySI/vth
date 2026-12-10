import { expect, test } from "@playwright/test";
import { cli, download } from "./cli";

test("new alpha: select datasets at two resolutions, transform, generate the code, run it", async ({ page, request }) => {
  await download(request, "wiz_1m", ["ALPHA"], "1m", "2024-01-01", "2024-01-08");
  await download(request, "wiz_1d", ["ALPHA", "BRAVO"], "1d", "2024-01-01", "2024-03-01");
  await page.goto("/alphas");
  await page.getByRole("button", { name: "New alpha" }).click();
  await expect(page).toHaveURL(/\/alphas\/new/);

  // 1. select datasets: the same instrument at 1m and 1d, and another at 1d
  await expect(page.getByRole("button", { name: /Select datasets/ })).toHaveAttribute("aria-current", "step");
  await page.getByRole("button", { name: /^Next/ }).isDisabled();
  await page.getByLabel("ALPHA 1m", { exact: true }).check();
  await page.getByLabel("ALPHA 1d", { exact: true }).check();
  await page.getByLabel("BRAVO 1d", { exact: true }).check();
  await page.getByRole("button", { name: /^Next/ }).click();

  // 2. transform and merge: a 1d panel, ALPHA read at 1m (resampled up), ALPHA is the clock
  await expect(page.getByLabel("Panel bar size")).toHaveValue("1d");
  await page.getByLabel("Clock").selectOption("ALPHA");
  await page.getByLabel("Read ALPHA at").selectOption("1m");
  await expect(page.getByText("resampled from 1m")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("as stored")).toBeVisible(); // BRAVO
  await expect(page.getByText(/rows · 2 symbols · 1d bars/)).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "age_s" })).toBeVisible();
  await page.getByRole("button", { name: /^Next/ }).click();

  // 3. the alpha: a readable random name, a template, the generated data block
  const name = page.getByLabel("Alpha name");
  await expect(name).toHaveValue(/^[a-z]+_[a-z]+(_\d+)?$/, { timeout: 15_000 });
  const chosen = await name.inputValue();
  await page.getByRole("button", { name: /Another name/ }).click();
  await expect(name).toHaveValue(/^[a-z]+_[a-z]+(_\d+)?$/);
  await page.getByRole("button", { name: /Trend/ }).click();
  const code = page.locator("pre").first();
  await expect(code).toContainText("data={");
  await expect(code).toContainText('"read_at": {"ALPHA": "1m"}');
  await expect(code).toContainText('"align_to": "ALPHA"');
  await expect(code).toContainText("def ");
  const finalName = await name.inputValue();
  await page.getByRole("button", { name: /Create alpha and open it/ }).click();

  // the Studio opens on the alpha's own data and runs it without picking a dataset
  await expect(page).toHaveURL(new RegExp(`/alphas/${finalName}$`));
  await expect(page.locator(".monaco-editor").first()).toBeVisible();
  await expect(page.getByLabel("Dataset")).toHaveValue("");
  await expect(page.getByText(/df is built from the OHLCV store/)).toBeVisible();
  await page.locator("aside select").nth(1).selectOption("binance_perp"); // the profile: it may go short
  await page.getByRole("button", { name: /Run backtest/ }).click();
  await expect(page.getByText("Sharpe", { exact: true })).toBeVisible({ timeout: 40_000 });
  void chosen;

  // the library lists it: an alpha over instruments shows no data recipe, only its name
  await page.goto("/alphas");
  await expect(page.getByRole("button", { name: new RegExp(`Open alpha ${finalName}`) })).toBeVisible();
  await cli(request, ["alphas", "delete", finalName]);
  for (const id of ["wiz_1m", "wiz_1d", `data_${finalName}`]) await cli(request, ["data", "delete", id]);
  await cli(request, ["ohlcv", "delete", "--sources", "synthetic"]);
});
