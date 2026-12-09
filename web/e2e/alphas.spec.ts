import { expect, test } from "@playwright/test";
import { cli, download } from "./cli";

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample"]);
  await cli(request, ["alphas", "new", "e2e_second", "--template", "momentum"]);
  await cli(request, ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "-P", "lookback=10"]);
  await cli(request, ["backtest", "-a", "e2e_second", "-d", "sample_panel", "-P", "lookback=20"]);
});
test.afterAll(async ({ request }) => {
  await cli(request, ["alphas", "delete", "e2e_second"]);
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
  // a run id is 16 hex characters (Spec 12 section 5.2)
  await expect(dialog.getByRole("link", { name: /^[0-9a-f]{16}$/ }).first()).toBeVisible();
  await dialog.getByRole("tab", { name: "Parameters" }).click();
  await expect(dialog.getByRole("cell", { name: "lookback" })).toBeVisible();
  await dialog.getByRole("tab", { name: "Code" }).click();
  await expect(dialog.getByText("register_alpha").first()).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await page.getByRole("button", { name: "Clear the pool" }).click();
  await expect(page.getByText("The pool is empty.")).toBeVisible();
});

test("pool: combine with equal, Inverse Vol and custom weights", async ({ page }) => {
  await page.goto("/alphas?tab=pool&pool=e2e_second,sample_momentum");
  const combiner = page.getByTestId("combiner");
  await expect(combiner.getByText("Risk: combined and each alpha on its own days")).toBeVisible({ timeout: 20_000 });
  await expect(combiner.getByText("Diversification ratio", { exact: true })).toBeVisible();
  await expect(combiner.getByLabel("Weight of e2e_second")).toHaveValue("50.0");
  await expect(combiner.getByText(/Turnover reduction is not shown/)).toBeVisible();
  // the preset fills the editor with the weights the server fitted, and says they are in-sample
  await combiner.getByRole("button", { name: "Inverse Vol" }).click();
  await expect(combiner.getByText(/in-sample, not out of sample/)).toBeVisible({ timeout: 20_000 });
  await expect(combiner.getByLabel("Weight of e2e_second")).not.toHaveValue("50.0");
  // own weights: a bad one is refused before asking, a good one is applied
  await combiner.getByLabel("Weight of e2e_second").fill("-1");
  await expect(combiner.getByRole("button", { name: "Apply custom weights" })).toBeDisabled();
  await combiner.getByLabel("Weight of e2e_second").fill("3");
  await combiner.getByLabel("Weight of sample_momentum").fill("1");
  await combiner.getByRole("button", { name: "Apply custom weights" }).click();
  await expect(combiner.locator("table.grid tbody tr").filter({ hasText: "e2e_second" })).toContainText("75.0%", { timeout: 20_000 });
  await expect(combiner.getByText(/in-sample, not out of sample/)).toHaveCount(0);
});

test("the theme switch sets light and dark and the sidebar hides", async ({ page }) => {
  await page.goto("/");
  // The theme is chosen in the System menu at the bottom of the sidebar.
  const theme = async (name: string) => {
    const trigger = page.getByRole("button", { name: /^System/ });
    if ((await trigger.getAttribute("aria-expanded")) !== "true") await trigger.click();
    await page.getByRole("group", { name: "Theme" }).getByRole("menuitemcheckbox", { name, exact: true }).click();
  };
  await theme("Light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await theme("Dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await theme("Auto");
  await expect(page.locator("html")).not.toHaveAttribute("data-theme", /.+/);
  await page.getByRole("button", { name: "Hide sidebar" }).click();
  await expect(page.getByRole("button", { name: "Show sidebar" })).toBeVisible();
  await page.getByRole("button", { name: "Show sidebar" }).click();
});
