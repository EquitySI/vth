import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The book backtest form (S-36) and a book run's legs (S-09) on the real server of `make web-e2e`: `examples generate` makes
// the example data, alphas and profiles in its temporary home; the form builds the book of two legs from them (stocks
// with an alpha, a hedge on the index future), Check passes, Start makes the run, and the run detail shows the book and
// both legs. Nothing leaves the PC: the page calls only the server it came from.

const STOCKS = { profile: "sim_stock_example", dataset: "example_sim", alpha: "demo_momentum" };
const HEDGE = { profile: "sim_future_roll_example", dataset: "example_fut", symbol: "SIMF1M" };

async function names(request: APIRequestContext, argv: string[]): Promise<string[]> {
  const body = await (await cli(request, argv)).json();
  return ((body.data?.items ?? []) as { id?: string; name?: string }[]).map((item) => item.id ?? item.name ?? "");
}

let before: { datasets: string[]; alphas: string[]; runs: string[] } | null = null;

test.beforeAll(async ({ request }) => {
  before = {
    datasets: await names(request, ["data", "list", "--all"]),
    alphas: await names(request, ["alphas", "list"]),
    runs: await names(request, ["runs", "list", "--page-size", "100"]),
  };
  const made = await cli(request, ["examples", "generate"]);
  expect(made.ok()).toBeTruthy();
  const shown = await cli(request, ["data", "show", HEDGE.dataset]);
  expect(shown.ok()).toBeTruthy();
});

// The examples leave datasets, demo alphas and runs that the other specs would find in the same home: they go when the file is done (the two example profiles stay: `vth` has no command that deletes one, and nothing else lists them).
test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  if (before) {
    const kept = before;
    for (const id of (await names(api, ["runs", "list", "--page-size", "100"])).filter((id) => !kept.runs.includes(id))) await cli(api, ["runs", "delete", id, "--yes"]);
    for (const id of (await names(api, ["data", "list", "--all"])).filter((id) => !kept.datasets.includes(id))) await cli(api, ["data", "delete", id]);
    for (const name of (await names(api, ["alphas", "list"])).filter((name) => !kept.alphas.includes(name))) await cli(api, ["alphas", "delete", name]);
    await cli(api, ["ohlcv", "delete", "--sources", "synthetic", "--markets", "factor-sim"]);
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

async function pick(page: Page, name: RegExp, option: RegExp | string, index = 0) {
  await page.getByRole("combobox", { name }).nth(index).click();
  await page.getByRole("option", { name: option }).first().click();
}

test("a book of two legs: the form checks it, Start makes the run, and the run shows the book and both legs", async ({ page }) => {
  test.setTimeout(240_000);
  const outside = watchOutside(page);
  await page.goto("/runs/book");
  await expect(page.getByRole("heading", { level: 1, name: "New book backtest" })).toBeVisible();
  await expect(page.getByLabel("Name", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Start" })).toBeDisabled();

  await page.getByLabel("Name", { exact: true }).fill("e2e_hedged");
  // The book's currency is the one of its legs' profiles: every leg of a book uses it (Spec 10 section 13.1).
  await pick(page, /^Currency/, /^USD$/);
  await page.getByLabel("Initial cash").fill("1000000");
  await page.getByLabel("Start", { exact: true }).fill("2022-01-03");
  await page.getByLabel("End", { exact: true }).fill("2024-12-30");

  // Leg 1 trades an example alpha on the stock profile; its profile names the kind and the currency.
  await page.getByRole("combobox", { name: /^Profile/ }).first().click();
  await expect(page.getByRole("option", { name: new RegExp(`^${STOCKS.profile}.*stock, USD`) })).toBeVisible();
  await expect(page.getByRole("option", { name: new RegExp(`^${HEDGE.profile}.*future, USD`) })).toBeVisible();
  await page.getByRole("option", { name: new RegExp(`^${STOCKS.profile}`) }).click();
  await pick(page, /^Dataset/, new RegExp(`^${STOCKS.dataset}`));
  await pick(page, /^Alpha/, STOCKS.alpha);

  // Leg 2 hedges leg 1 on one symbol of the futures dataset.
  await page.getByRole("button", { name: "Add leg" }).click();
  await page.getByRole("radio", { name: "Hedge" }).click();
  await pick(page, /^Profile/, new RegExp(`^${HEDGE.profile}`), 1);
  await pick(page, /^Dataset/, new RegExp(`^${HEDGE.dataset}`), 1);
  await pick(page, /^Symbol/, HEDGE.symbol);
  await expect(page.getByRole("combobox", { name: /^Hedges leg/ })).toContainText("leg_1");

  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(page.getByText("Check passed")).toBeVisible({ timeout: 60_000 });
  const start = page.getByRole("button", { name: "Start", exact: true });
  await expect(start).toBeEnabled();

  // A change after the check turns Start off until it is checked again.
  await page.getByLabel("Name", { exact: true }).fill("e2e_hedged_two");
  await expect(page.getByText("Edited since the last check")).toBeVisible();
  await expect(start).toBeDisabled();
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(page.getByText("Check passed")).toBeVisible({ timeout: 60_000 });

  await start.click();
  await expect(page).toHaveURL(/\/runs\/[0-9a-f]{16}$/, { timeout: 120_000 });

  // The run: the book first, then a card for each leg with its profile and kind, and the hedge leg's realized ratio.
  await expect(page.getByRole("group", { name: /^Result of the book of / })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("heading", { level: 2, name: "Legs" })).toBeVisible();
  const stocks = page.getByRole("heading", { level: 3, name: "Leg leg_1" });
  const hedge = page.getByRole("heading", { level: 3, name: "Leg leg_2" });
  await expect(stocks).toBeVisible();
  await expect(hedge).toBeVisible();
  await expect(page.getByText(STOCKS.profile, { exact: true })).toBeVisible();
  await expect(page.getByText(HEDGE.profile, { exact: true })).toBeVisible();
  await expect(page.getByText(`Alpha ${STOCKS.alpha}`)).toBeVisible();
  await expect(page.getByText(new RegExp(`^Hedges leg leg_1 with ${HEDGE.symbol}, ratio 1\\.00`))).toBeVisible();
  await expect(page.getByText("Realized hedge ratio")).toBeVisible();
  await expect(page.getByRole("slider", { name: "Values of Leg leg_1 equity" })).toBeVisible();
  await expect(page.getByRole("slider", { name: "Values of Leg leg_2 equity" })).toBeVisible();

  expect(outside).toEqual([]);
});

test("a book the engine refuses: the problem is under its field and Start stays off", async ({ page }) => {
  await page.goto("/runs/book");
  await expect(page.getByLabel("Name", { exact: true })).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Name", { exact: true }).fill("e2e_refused");
  await pick(page, /^Currency/, /^USD$/);
  await page.getByLabel("Initial cash").fill("1000000");
  await page.getByLabel("Start", { exact: true }).fill("2022-01-03");
  await page.getByLabel("End", { exact: true }).fill("2024-12-30");
  await pick(page, /^Profile/, new RegExp(`^${STOCKS.profile}`));
  // A dataset that does not cover the book's period is one the engine refuses.
  await page.getByLabel("Start", { exact: true }).fill("2010-01-04");
  await pick(page, /^Dataset/, new RegExp(`^${STOCKS.dataset}`));
  await pick(page, /^Alpha/, STOCKS.alpha);
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(page.getByText(/The check found \d problems?/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Start", exact: true })).toBeDisabled();
  await expect(page.getByText(/problems? found/)).toBeVisible();
});
