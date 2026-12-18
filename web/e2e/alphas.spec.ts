import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The alpha library, an alpha's detail and the pool (S-04 to S-06) on a real server with a temporary home. The home holds
// `sample_momentum` with a backtest; this file adds two alphas with a backtest each on the sample dataset, and one alpha over a
// universe that has none. The screens call only the server they came from; `VT_SHOTS` writes a screenshot of each state.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const UNIVERSE = { universe: { bar: "1d", markets: ["binance_spot"], filter: { search: "", categories: [], top: 2, min_value: null }, include: [], exclude: [] } };

async function names(request: APIRequestContext, command: string[], key: string): Promise<string[]> {
  const listed = await cli(request, command);
  return ((await listed.json()).data.items as Record<string, string>[]).map((item) => item[key] ?? "");
}

const MOMENTUM = "e2e_momentum";
const REVERSION = "e2e_reversion";
const SEEDED = [
  { name: MOMENTUM, template: "momentum" },
  { name: REVERSION, template: "mean_reversion" },
];

let before: { alphas: string[]; runs: string[] } | null = null;

test.beforeAll(async ({ request }) => {
  test.setTimeout(600_000);
  before = { alphas: await names(request, ["alphas", "list"], "name"), runs: await names(request, ["runs", "list", "--page-size", "200"], "id") };
  for (const { name, template } of SEEDED) {
    expect((await cli(request, ["alphas", "new", name, "--template", template])).ok()).toBeTruthy();
    expect((await cli(request, ["backtest", "--alpha", name, "--dataset", "sample_panel"])).ok()).toBeTruthy();
  }
  expect((await cli(request, ["alphas", "new", "e2e_universe", "--template", "cross_sectional", "--data", JSON.stringify(UNIVERSE)])).ok()).toBeTruthy();
});

// The alphas and runs this file made go when it is done, so the other specs find the home as it was.
test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  if (before) {
    const kept = before;
    for (const id of (await names(api, ["runs", "list", "--page-size", "200"], "id")).filter((id) => !kept.runs.includes(id))) await cli(api, ["runs", "delete", id, "--yes"]);
    for (const name of (await names(api, ["alphas", "list"], "name")).filter((name) => !kept.alphas.includes(name))) await cli(api, ["alphas", "delete", name]);
  }
  await api.dispose();
});

/** The requests that leave for another origin than the server's. */
function watchOutside(page: Page): string[] {
  const outside: string[] = [];
  const origin = new URL(process.env.VT_E2E_URL ?? "http://127.0.0.1").origin;
  page.on("request", (call) => {
    if (/^https?:/.test(call.url()) && new URL(call.url()).origin !== origin) outside.push(call.url());
  });
  return outside;
}

const table = (page: Page) => page.getByRole("region", { name: "Alphas", exact: true });
const row = (page: Page, name: string) => table(page).locator("tbody tr").filter({ hasText: name });

test("the library lists the seeded alphas with the metrics of their latest run and the data line of a universe", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto("/research/alphas");
  await expect(row(page, "e2e_momentum")).toBeVisible();
  for (const name of ["e2e_reversion", "sample_momentum"]) await expect(row(page, name)).toBeVisible();
  // the five items of the metrics line: a percentage for the return, the drawdown, the fee, the win rate
  await expect(row(page, "e2e_momentum")).toContainText(/[+-]\d+\.\d\s%/);
  await expect(row(page, "e2e_momentum")).toContainText(/\d+\s%/);
  // an alpha with a universe names its datasets; one over instruments names none; one with no backtest says so
  await expect(row(page, "e2e_universe")).toContainText("binance_spot_1d");
  await expect(row(page, "e2e_universe")).toContainText("No backtest");
  await expect(row(page, "sample_momentum")).not.toContainText("_1d");
  await expect(page.getByText(/\d+ alphas, \d+ with a backtest\./)).toBeVisible();
  await shot(page, "library");
  expect(outside).toEqual([]);
});

test("search and sort stay in the address, and the addresses of today still work", async ({ page }) => {
  await page.goto("/research/alphas");
  await page.getByRole("textbox", { name: "Search alphas" }).fill("e2e_rev");
  await expect(page).toHaveURL(/\/alphas\?q=e2e_rev$/);
  await expect(row(page, "e2e_reversion")).toBeVisible();
  await expect(row(page, "e2e_momentum")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("textbox", { name: "Search alphas" })).toHaveValue("e2e_rev");
  await page.getByRole("textbox", { name: "Search alphas" }).fill("");
  await table(page).getByRole("button", { name: /^Sharpe/ }).click();
  await expect(page).toHaveURL(/\/alphas\?sort=sharpe_ratio&dir=desc$/);
  // `?tab=pool` lands on `?view=pool`, and `?open=<name>` opens the detail
  await page.goto("/research/alphas?tab=pool&pool=e2e_momentum,e2e_reversion");
  await expect(page).toHaveURL(/\/alphas\?pool=e2e_momentum,e2e_reversion&view=pool$/);
  await page.goto("/research/alphas?open=e2e_reversion");
  await expect(page.getByRole("dialog").getByText("Latest backtest")).toBeVisible();
});

test("the detail shows the description, the latest run with its curve, the parameters, the source and the runs", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto("/research/alphas");
  await page.getByRole("button", { name: /Open alpha e2e_momentum/ }).click();
  await expect(page).toHaveURL(/\/alphas\?open=e2e_momentum$/);
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Latest backtest")).toBeVisible();
  await expect(dialog.getByRole("img", { name: /Equity/ })).toBeVisible();
  await expect(dialog.getByRole("button", { name: /^Open run [0-9a-f]{16}$/ }).first()).toBeVisible();
  await expect(dialog.getByRole("region", { name: "Parameters" })).toBeVisible();
  await expect(dialog.getByText("register_alpha").first()).toBeVisible();
  await expect(dialog.getByRole("region", { name: "Runs of e2e_momentum" })).toBeVisible();
  await shot(page, "detail");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(/\/alphas$/);
  expect(outside).toEqual([]);
});

test("an alpha with no backtest says so, with Open in Studio, and one with a universe names its data", async ({ page }) => {
  await page.goto("/research/alphas?open=e2e_universe");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("No backtest of this alpha yet")).toBeVisible();
  await expect(dialog.getByText("binance_spot_1d").first()).toBeVisible();
  // the symbols of the list that the dataset does not hold send to the datasets list, searched for the dataset
  await expect(dialog.getByText(/symbols? (is|are) not downloaded/)).toBeVisible();
  await shot(page, "detail-empty");
  await dialog.getByRole("button", { name: "Download binance_spot_1d" }).click();
  await expect(page).toHaveURL(/\/datasets\?q=binance_spot_1d$/);
});

test("two alphas added to the pool show the heat map, the members and the weighted pool", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto("/research/alphas");
  await page.getByRole("checkbox", { name: "Tick alpha e2e_momentum for the pool" }).check();
  await page.getByRole("checkbox", { name: "Tick alpha e2e_reversion for the pool" }).check();
  await expect(page.getByText("2 of 40 ticked for the pool")).toBeVisible();
  await page.getByRole("button", { name: /Open pool/ }).click();
  await expect(page).toHaveURL(/view=pool/);
  await expect(page.getByRole("region", { name: "Correlation of the pool" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Pool Sharpe (252-day year)")).toBeVisible();
  await expect(page.getByRole("region", { name: "Members of the pool" })).toBeVisible();
  const combiner = page.getByTestId("combiner");
  await expect(combiner.getByText("Risk: combined and each alpha on its own days")).toBeVisible({ timeout: 30_000 });
  await shot(page, "pool");
  // a member opens its detail over the pool
  await page.getByRole("button", { name: /Open alpha e2e_reversion/ }).click();
  await expect(page.getByRole("dialog").getByText("Latest backtest")).toBeVisible();
  await page.keyboard.press("Escape");
  expect(outside).toEqual([]);
});

test("the pool of one alpha has its figures and no heat map, and an empty pool says so", async ({ page }) => {
  await page.goto("/research/alphas?view=pool&pool=e2e_momentum");
  await expect(page.getByText("Pool Sharpe (252-day year)")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("One alpha is in the pool")).toBeVisible();
  await expect(page.getByRole("region", { name: "Correlation of the pool" })).toHaveCount(0);
  await shot(page, "pool-one");
  await page.goto("/research/alphas?view=pool&pool=");
  await expect(page.getByText("The pool is empty")).toBeVisible();
  await expect(page.getByText("Tick alphas in the Library to add them.")).toBeVisible();
  await shot(page, "pool-empty");
});

test("Add to pool in the detail puts the alpha in the address", async ({ page }) => {
  await page.goto("/research/alphas?open=e2e_momentum");
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("Latest backtest")).toBeVisible();
  await dialog.getByRole("button", { name: "Add to pool" }).click();
  await expect(page).toHaveURL(/pool=e2e_momentum/);
  await expect(dialog.getByRole("button", { name: "Remove from pool" })).toBeVisible();
});

test("pool: combine with equal, Inverse Vol and custom weights", async ({ page }) => {
  await page.goto("/research/alphas?view=pool&pool=e2e_momentum,e2e_reversion");
  const combiner = page.getByTestId("combiner");
  await expect(combiner.getByText("Risk: combined and each alpha on its own days")).toBeVisible({ timeout: 30_000 });
  await expect(combiner.getByText("Diversification ratio", { exact: true })).toBeVisible();
  await expect(combiner.getByLabel("Weight of e2e_momentum")).toHaveValue("50.0");
  await expect(combiner.getByText(/Turnover reduction is not shown/)).toBeVisible();
  // the preset fills the editor with the weights the server fitted, and says they are in-sample
  await combiner.getByRole("button", { name: "Inverse Vol" }).click();
  await expect(combiner.getByText(/in-sample, not out of sample/)).toBeVisible({ timeout: 30_000 });
  await expect(combiner.getByLabel("Weight of e2e_momentum")).not.toHaveValue("50.0");
  // own weights: a bad one is refused before asking, a good one is applied
  await combiner.getByLabel("Weight of e2e_momentum").fill("-1");
  await expect(combiner.getByRole("button", { name: "Apply custom weights" })).toBeDisabled();
  await combiner.getByLabel("Weight of e2e_momentum").fill("3");
  await combiner.getByLabel("Weight of e2e_reversion").fill("1");
  await combiner.getByRole("button", { name: "Apply custom weights" }).click();
  await expect(combiner.locator("table.grid tbody tr").filter({ hasText: "e2e_momentum" })).toContainText("75.0%", { timeout: 30_000 });
  await expect(combiner.getByText(/in-sample, not out of sample/)).toHaveCount(0);
});

/** Answers `data markets list` the way the server does when the broker's site cannot be reached, and every other command as the
 * server does. Returns how many times the markets list was asked for. */
async function refuseMarkets(page: Page): Promise<{ asked: number }> {
  const seen = { asked: 0 };
  await page.route("**/api/v1/cli", async (route) => {
    const argv = (route.request().postDataJSON() as { argv: string[] }).argv;
    if (argv.slice(0, 3).join(" ") !== "data markets list") return route.continue();
    seen.asked += 1;
    const error = { code: "DATA_ERROR", message: "cannot reach data-api.binance.vision: All connection attempts failed. Check the network and retry." };
    return route.fulfill({ contentType: "application/json", body: JSON.stringify({ ok: false, schema: "vt.error.v1", error }) });
  });
  return seen;
}

test("new alpha with no network: the templates show at once, and the markets list fails beside the picker only", async ({ page }) => {
  const markets = await refuseMarkets(page);
  const started = Date.now();
  await page.goto("/research/alphas/new");
  // the templates and the file preview do not wait for the markets list
  await expect(page.getByRole("radio", { name: /Trend/ })).toBeVisible({ timeout: 5_000 });
  expect(Date.now() - started).toBeLessThan(5_000);
  await expect(page.getByText("The templates did not load")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Preview of the new file" })).toBeVisible({ timeout: 15_000 });
  // the picker says its own thing: the markets list, not the templates
  const data = page.getByRole("alert").filter({ hasText: "The markets list did not load" });
  await expect(data).toBeVisible();
  await expect(data.getByText(/cannot reach data-api\.binance\.vision/)).toBeVisible();
  await shot(page, "new-alpha-offline");
  // the name still works, and Create alpha says what is missing
  await page.getByLabel("Name of the alpha").fill("offline_probe");
  await expect(page.getByRole("button", { name: "Create alpha" })).toBeDisabled();
  await expect(page.getByText("choose at least one symbol under Data")).toBeVisible();
  // Try again asks for the markets list alone
  const before = markets.asked;
  await data.getByRole("button", { name: "Try again" }).click();
  await expect.poll(() => markets.asked).toBe(before + 1);
  await expect(page.getByRole("radio", { name: /Trend/ })).toBeVisible();
});

test("new alpha with no network: a local dataset is listed, a symbol is chosen and the alpha is created (QA-05 N-02)", async ({ page, request }) => {
  const markets = await refuseMarkets(page);
  const outside = watchOutside(page);
  await page.goto("/research/alphas/new");
  // Data starts from the datasets of this PC: the sample panel and the lists of the broker markets, with the markets call refused
  const sample = page.getByRole("checkbox", { name: /^sample_panel \(local dataset\)/ });
  await expect(sample).toBeVisible({ timeout: 5_000 });
  await expect(page.getByRole("checkbox", { name: /^Binance Spot/ })).toBeVisible();
  await expect(page.getByRole("alert").filter({ hasText: "The markets list did not load" })).toBeVisible();
  expect(markets.asked).toBeGreaterThan(0);
  await shot(page, "new-alpha-offline-local");

  await page.getByLabel("Name of the alpha").fill("offline_panel");
  const create = page.getByRole("button", { name: "Create alpha" });
  await expect(create).toBeDisabled();
  await sample.check();
  await expect(page.getByText(/^5 symbols from 1 dataset: sample_panel \(local dataset\)/)).toBeVisible();
  await page.getByRole("checkbox", { name: "Use XRPUSDT of sample_panel (local dataset)" }).uncheck();
  await expect(page.getByText(/^4 symbols from 1 dataset/)).toBeVisible();
  await expect(create).toBeEnabled();
  await shot(page, "new-alpha-offline-picked");
  await create.click();
  await expect(page).toHaveURL(/\/alphas\/offline_panel$/, { timeout: 30_000 });

  // The alpha exists, and carries the symbols picked as the instruments it reads
  const shown = (await (await cli(request, ["alphas", "show", "offline_panel"])).json()).data as { data: { instruments: string[]; interval: string } };
  expect(shown.data.instruments).toEqual(["BNBUSDT", "BTCUSDT", "ETHUSDT", "SOLUSDT"]);
  expect(shown.data.interval).toBe("60m");
  expect(outside).toEqual([]);
});

test("new alpha: when the markets list answers it adds its entries and lists nothing twice", async ({ page }) => {
  await page.goto("/research/alphas/new");
  await expect(page.getByRole("checkbox", { name: /^Binance Spot/ })).toHaveCount(1, { timeout: 30_000 });
  await expect(page.getByText(/Reading the markets list/)).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByRole("checkbox", { name: /^Binance Spot/ })).toHaveCount(1);
  await expect(page.getByRole("checkbox", { name: /^sample_panel/ })).toHaveCount(1);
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
