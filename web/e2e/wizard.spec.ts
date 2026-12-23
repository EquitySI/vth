import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

// New alpha (S-07, Spec 16 section 18.7) on a real server with a temporary home. The server's web requests go to a closed port, so
// no market can be ranked there: the home holds the list file of each broker market (`scripts/web_e2e.py`), and this test only
// reads them. It picks a market, drops a symbol from the preview, and creates the alpha over what is left.

const NAME = "wiz_universe";
const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
};

test.afterAll(async ({ request }) => {
  await cli(request, ["alphas", "delete", NAME]);
});

test("new alpha: pick a market, tick a symbol off, choose a template, create it, and the alpha holds that universe", async ({ page, request }) => {
  await page.goto("/research/alphas");
  await page.getByRole("button", { name: "New alpha" }).click();
  await expect(page).toHaveURL(/\/alphas\/new/);

  // the name, then the data: a bar size, a market of the lists the home holds, the symbols it picks
  await page.getByLabel("Name of the alpha").fill(NAME);
  await expect(page.getByRole("button", { name: "Create alpha" })).toBeDisabled();
  await page.getByRole("checkbox", { name: /^Binance Spot/ }).check();
  const found = page.getByRole("table", { name: "Symbols found" });
  await expect(found.getByText("BTCUSDT")).toBeVisible();
  await expect(found.getByText("ETHUSDT")).toBeVisible();
  await expect(found.getByText("SOLUSDT")).toBeVisible();
  await expect(page.getByText("3 symbols from 1 dataset: Binance Spot")).toBeVisible();
  // none of the lists' symbols has its bars yet: the dataset is not downloaded, and each symbol says Missing
  await expect(page.getByText(/not downloaded/).first()).toBeVisible();
  await expect(found.getByText("Missing")).toHaveCount(3);

  // a symbol ticked off goes to `exclude`
  await found.getByRole("row").filter({ hasText: "ETHUSDT" }).getByRole("checkbox").uncheck();
  await expect(page.getByText("2 symbols from 1 dataset: Binance Spot")).toBeVisible();

  // the template and the file it will write, with the name and the data in it
  await page.getByRole("radio", { name: /Trend/ }).check();
  const preview = page.getByRole("region", { name: "Preview of the new file" });
  await expect(preview).toContainText(NAME, { timeout: 15_000 });
  await expect(preview).toContainText("universe");
  await shot(page, "new-alpha-universe");
  await page.getByRole("button", { name: "Create alpha" }).click();

  // the new alpha opens on Results: it has not run yet, and its Setup names the data it reads
  await expect(page).toHaveURL(new RegExp(`/research/alphas/${NAME}$`));
  await expect(page.getByText("This alpha has not run yet")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("tab", { name: "Setup" }).click();
  await expect(page.getByRole("table", { name: "Data" })).toContainText("binance_spot_1d", { timeout: 30_000 });

  // what `alphas show` gives is the universe the screen showed
  const shown = await (await cli(request, ["alphas", "show", NAME])).json();
  expect(shown.data.universe).toEqual({
    bar: "1d",
    markets: ["binance_spot"],
    filter: { search: "", categories: [], top: null, min_value: null },
    include: [],
    exclude: ["binance_spot:ETHUSDT"],
  });

  // the library lists it by its name
  await page.goto("/research/alphas");
  await expect(page.getByRole("button", { name: new RegExp(`Open alpha ${NAME}`) })).toBeVisible();
});
