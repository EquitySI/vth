import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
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

const DECLARED = "e2e_setup";
const DECLARED_SOURCE = `"""A momentum alpha with a run setup."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="${DECLARED}",
    lookback=20,
    ranges={
        "window": {"min": 5, "max": 40, "step": 5, "grid": [10, 20]},
        "scale": {"min": 0.5, "max": 2.0, "step": 0.5},
    },
)
def ${DECLARED}(df: DataFrame, window: int = 10, scale: float = 1.0) -> Series:
    """Buys when the close is above its moving average."""
    return (df["close"] > ta.ts_sma(df["close"], window)) * scale
`;

let before: { alphas: string[]; runs: string[] } | null = null;

test.beforeAll(async ({ request }) => {
  test.setTimeout(600_000);
  before = { alphas: await names(request, ["alphas", "list"], "name"), runs: await names(request, ["runs", "list", "--page-size", "200"], "id") };
  for (const { name, template } of SEEDED) {
    expect((await cli(request, ["alphas", "new", name, "--template", template])).ok()).toBeTruthy();
    expect((await cli(request, ["backtest", "--alpha", name, "--dataset", "sample_panel"])).ok()).toBeTruthy();
  }
  expect((await cli(request, ["alphas", "new", "e2e_universe", "--template", "cross_sectional", "--data", JSON.stringify(UNIVERSE)])).ok()).toBeTruthy();
  // An alpha that declares its ranges, with one backtest on the sample dataset (the dataset its Setup then reads).
  const saved = await request.post("/api/v1/cli", { data: { argv: ["alphas", "save", DECLARED, "-"], stdin: DECLARED_SOURCE } });
  expect((await saved.json()).ok).toBeTruthy();
  expect((await cli(request, ["backtest", "--alpha", DECLARED, "--dataset", "sample_panel"])).ok()).toBeTruthy();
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

const table = (page: Page) => page.getByRole("table", { name: "Alphas", exact: true });
const row = (page: Page, name: string) => table(page).locator("tbody tr").filter({ hasText: name });

test("the library lists the seeded alphas with the metrics of their latest run and the data line of a universe", async ({ page }) => {
  const outside = watchOutside(page);
  // wide enough for the Data column, which a narrower table drops first
  await page.setViewportSize({ width: 2400, height: 900 });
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
  await expect(page.getByText(/\d+ alphas, \d+ with a backtest\. Runs of the last 7 days\./)).toBeVisible();
  await shot(page, "library");
  expect(outside).toEqual([]);
});

test("search and sort stay in the address, and the addresses of today still work", async ({ page }) => {
  // The Agent Dock, open by default and 560 px wide since UX-08j, leaves the table too narrow for its headers to click.
  await page.addInitScript(() => localStorage.setItem("vt-dock", JSON.stringify({ open: false, width: 560, bot: "father", sessionByBot: {}, sendContext: true })));
  await page.goto("/research/alphas");
  await page.getByRole("searchbox", { name: "Search alphas" }).fill("e2e_rev");
  await expect(page).toHaveURL(/\/alphas\?q=e2e_rev$/);
  await expect(row(page, "e2e_reversion")).toBeVisible();
  await expect(row(page, "e2e_momentum")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("searchbox", { name: "Search alphas" })).toHaveValue("e2e_rev");
  await page.getByRole("searchbox", { name: "Search alphas" }).fill("");
  await table(page).getByRole("button", { name: /^Sharpe/ }).click();
  await expect(page).toHaveURL(/\/alphas\?sort=sharpe_ratio&dir=desc$/);
  // `?tab=pool` lands on `?view=pool`, and `?open=<name>` opens the alpha's page
  await page.goto("/research/alphas?tab=pool&pool=e2e_momentum,e2e_reversion");
  await expect(page).toHaveURL(/\/alphas\?pool=e2e_momentum,e2e_reversion&view=pool$/);
  await page.goto("/research/alphas?open=e2e_reversion");
  await expect(page).toHaveURL(/\/research\/alphas\/e2e_reversion$/);
  await expect(page.getByRole("heading", { level: 1, name: "e2e_reversion" })).toBeVisible();
});

test("an alpha with no backtest says so on its page, and its Setup names the data of its universe", async ({ page }) => {
  await page.goto("/research/alphas?open=e2e_universe");
  await expect(page).toHaveURL(/\/research\/alphas\/e2e_universe$/);
  await expect(page.getByText("This alpha has not run yet")).toBeVisible({ timeout: 30_000 });
  await shot(page, "page-not-run");
  await page.getByRole("button", { name: "Open Setup" }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/e2e_universe\?tab=setup$/);
  await expect(page.getByRole("table", { name: "Data" })).toContainText("binance_spot_1d", { timeout: 30_000 });
});

test("two alphas added to the pool show the heat map and the members, and a member opens its page", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto("/research/alphas");
  await page.getByRole("checkbox", { name: "Tick alpha e2e_momentum for the pool" }).check();
  await page.getByRole("checkbox", { name: "Tick alpha e2e_reversion for the pool" }).check();
  const ticked = page.getByRole("toolbar", { name: "Selected rows" });
  await expect(ticked.getByText("2 selected")).toBeVisible();
  await page.getByRole("button", { name: /Open pool/ }).click();
  await expect(page).toHaveURL(/view=pool/);
  await expect(page.getByRole("region", { name: "Correlation of the pool" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Pool Sharpe (252-day year)")).toBeVisible();
  await expect(page.getByRole("region", { name: "Members of the pool" })).toBeVisible();
  await shot(page, "pool");
  await page.getByRole("button", { name: /Open alpha e2e_reversion/ }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/e2e_reversion$/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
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

// -- the list pattern (UX11-23): period, Filter, Columns, the row menu and the footer --------------------------------

test("the period goes to `alphas library`, the Filter narrows the rows, and the row menu opens the runs", async ({ page }) => {
  const outside = watchOutside(page);
  const asked: string[][] = [];
  page.on("request", (call) => {
    if (call.url().endsWith("/api/v1/cli") && call.method() === "POST") {
      const argv = (call.postDataJSON() as { argv?: string[] } | null)?.argv ?? [];
      if (argv[0] === "alphas" && argv[1] === "library") asked.push(argv);
    }
  });
  await page.setViewportSize({ width: 2400, height: 900 });
  await page.goto("/research/alphas?period=30d");
  await expect(row(page, "e2e_momentum")).toBeVisible();
  await expect(page.getByText(/Runs of the last 30 days\./)).toBeVisible();
  expect(asked[0]?.slice(0, 3)).toEqual(["alphas", "library", "--since"]);
  // Library and Pool are a segmented control at the start of the toolbar
  await expect(page.getByRole("radiogroup", { name: "Alphas view" }).getByRole("radio", { name: "Library" })).toBeChecked();
  // the Filter menu: an alpha with no backtest
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("menuitemcheckbox", { name: "No backtest" }).click();
  await expect(page).toHaveURL(/state=untested/);
  await expect(row(page, "e2e_universe")).toBeVisible();
  await expect(row(page, "e2e_momentum")).toHaveCount(0);
  await shot(page, "library-filter");
  await page.getByRole("button", { name: "Clear filters" }).first().click();
  await expect(row(page, "e2e_momentum")).toBeVisible();
  await expect(page).not.toHaveURL(/state=/);
  // Columns hides a column and the choice stays on reload
  await expect(table(page).getByRole("columnheader", { name: /^Description/ })).toBeVisible();
  await page.getByRole("button", { name: /^Columns/ }).click();
  await page.getByRole("menuitemcheckbox", { name: "Description" }).click();
  await page.keyboard.press("Escape");
  await expect(table(page).getByRole("columnheader", { name: /^Description/ })).toHaveCount(0);
  await page.reload();
  await expect(row(page, "e2e_momentum")).toBeVisible();
  await expect(table(page).getByRole("columnheader", { name: /^Description/ })).toHaveCount(0);
  await page.getByRole("button", { name: /^Columns/ }).click();
  await page.getByRole("menuitem", { name: "Show the usual columns" }).click();
  await page.keyboard.press("Escape");
  // the footer counts the rows and offers the page size
  await expect(page.getByRole("group", { name: "Pages" })).toContainText(/Rows 1 to \d+ of \d+/);
  // the row menu: Add to the pool, then Show its runs
  await page.getByRole("button", { name: "Actions of e2e_reversion" }).click();
  await page.getByRole("menuitem", { name: "Add to the pool" }).click();
  await expect(page).toHaveURL(/pool=e2e_reversion/);
  await page.getByRole("button", { name: "Actions of e2e_momentum" }).click();
  await page.getByRole("menuitem", { name: "Show its runs" }).click();
  await expect(page).toHaveURL(/\/research\/runs\?alpha=e2e_momentum/);
  expect(outside).toEqual([]);
});

// -- the alpha page (`/research/alphas/:name`): Results, Setup, Optimize and Code ---------------------------------

const tabs = (page: Page) => page.getByRole("tablist");

test("a library row opens the alpha's page on Results: the latest backtest with its three curves, and its runs", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto("/research/alphas");
  await page.getByRole("button", { name: /Open alpha e2e_momentum/ }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/e2e_momentum$/);
  await expect(page.getByRole("heading", { level: 1, name: "e2e_momentum" })).toBeVisible();
  await expect(tabs(page).getByRole("tab")).toHaveText(["Results", "Setup", "Optimize", "Code"]);
  await expect(page.getByRole("tab", { name: "Results" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("group", { name: "Latest result of e2e_momentum" })).toBeVisible();
  await expect(page.getByRole("img", { name: /^Cumulative return/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("img", { name: /^Drawdown/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /one bar for each trading day/ })).toBeVisible();
  await expect(page.getByRole("table", { name: "Runs of e2e_momentum" })).toBeVisible();
  // the tab's body is the page: it does not scroll on its own
  expect(await page.getByRole("tabpanel").evaluate((panel) => getComputedStyle(panel).overflowY)).not.toMatch(/auto|scroll/);
  await shot(page, "page-results");
  await page.getByRole("button", { name: /^Open run [0-9a-f]{16}$/ }).first().click();
  await expect(page).toHaveURL(/\/research\/runs\/[0-9a-f]{16}$/);
  expect(outside).toEqual([]);
});

test("Code shows the file read only, with Lint and Validate", async ({ page }) => {
  await page.goto("/research/alphas/e2e_momentum");
  await page.getByRole("tab", { name: "Code" }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/e2e_momentum\?tab=code$/);
  await expect(page.getByRole("tab", { name: "Code" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("register_alpha").first()).toBeVisible({ timeout: 30_000 });
  const actions = page.getByRole("toolbar", { name: "Code actions" });
  await expect(actions.getByRole("button", { name: "Save" })).toBeDisabled();
  await actions.getByRole("button", { name: "Lint" }).click();
  await expect(page.getByText(/^No problems in this version of the file/)).toBeVisible({ timeout: 30_000 });
  await actions.getByRole("button", { name: "Validate" }).click();
  await expect(page.getByText("Validation passed")).toBeVisible({ timeout: 60_000 });
});

test("Setup reads the declaration, refuses a period that ends before it starts, and runs the grid", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto(`/research/alphas/${DECLARED}?tab=setup`);
  const params = page.getByRole("table", { name: "Params" });
  await expect(params).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("checkbox", { name: "Grid of window" })).toBeChecked();
  await expect(page.getByLabel("Grid of window, from")).toHaveValue("10");
  await expect(page.getByLabel("Grid of window, to")).toHaveValue("20");
  await expect(page.getByText("3 combinations")).toBeVisible();
  // every symbol under one profile is one run: the matrix is drawn only for more than one cell
  await expect(page.getByRole("table", { name: "Run matrix" })).toHaveCount(0);
  await expect(page.getByText("Passed")).toBeVisible();
  await shot(page, "page-setup");
  // the engine refuses a period that ends before it starts: Run is off until it is put back
  const end = page.getByRole("textbox", { name: "End", exact: true });
  const kept = await end.inputValue();
  await end.fill("2024-01-01");
  await expect(page.getByText("Refused").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Run grid" })).toBeDisabled();
  await shot(page, "page-setup-refused");
  await end.fill(kept);
  await expect(page.getByText("Passed")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Run grid" }).click();
  await expect(page.getByText(/^Best of 3 trials: Sharpe ratio /)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("The run is done: 3 backtests stored.")).toBeVisible();
  // the look-ahead check came first, and Checks says that it passed
  await expect(page.getByText(/^Look-ahead: passed\. Cells checked: 1\. Bars tested: 6\.$/)).toBeVisible();
  await shot(page, "page-setup-done");
  // the runs it stored are on Results
  await page.getByRole("tab", { name: "Results" }).click();
  await expect(page).toHaveURL(new RegExp(`/research/alphas/${DECLARED}$`));
  await expect(page.getByRole("table", { name: `Runs of ${DECLARED}` }).getByText("New").first()).toBeVisible({ timeout: 30_000 });
  expect(outside).toEqual([]);
});

/** The streamed commands of the page that run a matrix (`alphas setup --run`). */
function watchRuns(page: Page): string[] {
  const started: string[] = [];
  page.on("request", (call) => {
    const body = call.method() === "POST" ? (call.postData() ?? "") : "";
    if (body.includes('"setup"') && body.includes('"--run"')) started.push(body);
  });
  return started;
}

/** An alpha of this file whose function is `body`. */
async function saveAlpha(request: APIRequestContext, name: string, body: string) {
  const stdin = `from vector_trading import DataFrame, Series, register_alpha\n\n\n@register_alpha(name="${name}")\ndef ${name}(df: DataFrame, window: int = 10) -> Series:\n${body}\n`;
  const saved = await request.post("/api/v1/cli", { data: { argv: ["alphas", "save", name, "-"], stdin } });
  expect((await saved.json()).ok).toBeTruthy();
}
const runsOf = (request: APIRequestContext, name: string) => names(request, ["runs", "list", "--alpha", name, "--page-size", "50"], "id");

test("Run asks for look-ahead first: an alpha that reads later bars is refused and starts no job, until its code changes (RA-10)", async ({ page, request }) => {
  const outside = watchOutside(page);
  const started = watchRuns(page);
  const name = "e2e_peeks";
  await saveAlpha(request, name, '    return df["close"] * 0.0 + float(len(df))');
  await page.goto(`/research/alphas/${name}?tab=setup`);
  const bar = page.getByRole("group", { name: "Run", exact: true });
  const run = bar.getByRole("button", { name: "Run", exact: true });
  await expect(run).toBeEnabled({ timeout: 30_000 });
  await run.click();
  const refusal = page.getByText(/^Look-ahead: the weight of \S+ at \S+ is \S+ with the later bars and \S+ without them\. The alpha uses future data\.$/);
  await expect(refusal).toBeVisible({ timeout: 60_000 });
  await expect(bar.getByText("Run is off: 1 check is refused above.")).toBeVisible();
  await expect(run).toBeDisabled();
  await refusal.scrollIntoViewIfNeeded();
  await shot(page, "page-lookahead-refused");
  expect(started).toEqual([]);
  expect(await runsOf(request, name)).toEqual([]);
  // the code is mended: Run is on again by itself, the check passes and the run starts
  await saveAlpha(request, name, '    return df["close"] * 0.0');
  await expect(run).toBeEnabled({ timeout: 30_000 });
  await run.click();
  await expect(page.getByText("The run is done: 1 backtest stored.")).toBeVisible({ timeout: 60_000 });
  expect(started).toHaveLength(1);
  expect(await runsOf(request, name)).toHaveLength(1);
  expect(outside).toEqual([]);
});

test("Stop ends the look-ahead check of an alpha that never ends, and nothing starts (RA-10)", async ({ page, request }) => {
  const started = watchRuns(page);
  const name = "e2e_hangs";
  await saveAlpha(request, name, "    while True:\n        pass");
  await page.goto(`/research/alphas/${name}?tab=setup`);
  const bar = page.getByRole("group", { name: "Run", exact: true });
  const run = bar.getByRole("button", { name: "Run", exact: true });
  await expect(run).toBeEnabled({ timeout: 30_000 });
  await run.click();
  await expect(bar.getByText("Checking for look-ahead")).toBeVisible();
  await shot(page, "page-lookahead-checking");
  const jobs = async () => ((await (await cli(request, ["jobs", "list"])).json()).data.items as { argv: string[]; state: string }[]).filter((job) => job.argv.includes(name) && job.argv.includes("--lookahead")).map((job) => job.state);
  await expect.poll(jobs, { timeout: 30_000 }).toEqual(["running"]);
  await bar.getByRole("button", { name: "Stop" }).click();
  await expect(bar.getByText("The run did not start. The look-ahead check was stopped.")).toBeVisible({ timeout: 30_000 });
  await expect(run).toBeEnabled();
  expect(started).toEqual([]);
  // the command ended with it: its row in Jobs is cancelled, and none runs
  await expect.poll(jobs, { timeout: 30_000 }).toEqual(["cancelled"]);
  expect(await runsOf(request, name)).toEqual([]);
});

test("Optimize fills the form from the declared ranges, asks first above the cap, and starts in the tab", async ({ page }) => {
  const outside = watchOutside(page);
  await page.goto(`/research/alphas/${DECLARED}?tab=optimize`);
  await expect(page.getByRole("table", { name: "Parameters to search" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByLabel("window from")).toHaveValue("10");
  await expect(page.getByLabel("window to")).toHaveValue("20");
  await expect(page.getByLabel("window step")).toHaveValue("5");
  await expect(page.getByLabel("Value of scale")).toHaveValue("1");
  await expect(page.getByText("int, default 10, 5 to 40 step 5")).toBeVisible();
  const start = page.getByRole("button", { name: "Start" });
  await expect(start).toBeEnabled({ timeout: 30_000 });
  await shot(page, "page-optimize");
  // a grid above the cap asks first; Change the grid closes the question and starts nothing
  await page.getByLabel("window step").fill("1");
  await page.getByLabel("window to").fill("400");
  await expect(page.getByText("391 combinations", { exact: true })).toBeVisible({ timeout: 30_000 });
  await start.click();
  const dialog = page.getByRole("dialog", { name: "This grid is above the cap" });
  await expect(dialog).toBeVisible();
  await shot(page, "page-optimize-cap");
  await dialog.getByRole("button", { name: "Change the grid" }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByLabel("window to").fill("20");
  await page.getByLabel("window step").fill("5");
  await expect(start).toBeEnabled({ timeout: 30_000 });
  await start.click();
  // it opens under the list, in the tab; its own page is one click away
  await expect(page.getByRole("button", { name: /^Open the page optimization [0-9a-f]{16}$/ })).toBeVisible({ timeout: 60_000 });
  await expect(page).toHaveURL(new RegExp(`/research/alphas/${DECLARED}\\?tab=optimize$`));
  expect(outside).toEqual([]);
});

// -- the alpha page header (UX11-23): Version, Duplicate, Archive, Copy id, and the period of the runs table ---------------

test("Duplicate makes a copy that opens on its own page, and Archive takes it out of the library", async ({ page, request }) => {
  const outside = watchOutside(page);
  const copy = "e2e_momentum_twin";
  await page.goto("/research/alphas/e2e_momentum");
  await expect(tabs(page)).toBeVisible();
  // the source the library read is stored: the Version menu names it and checks it
  await page.getByRole("button", { name: /Version$/ }).click();
  await expect(page.getByRole("menuitemcheckbox").first()).toHaveAttribute("aria-checked", "true");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "More about this alpha" }).click();
  await expect(page.getByRole("menuitem")).toHaveText(["Duplicate", "Archive", "Copy id"]);
  await page.getByRole("menuitem", { name: "Duplicate" }).click();
  const dialog = page.getByRole("dialog", { name: "Duplicate e2e_momentum" });
  await dialog.getByRole("textbox", { name: "New name" }).fill(copy);
  await shot(page, "page-duplicate");
  await dialog.getByRole("button", { name: "Duplicate" }).click();
  await expect(page).toHaveURL(new RegExp(`/research/alphas/${copy}$`));
  await expect(page.getByRole("heading", { level: 1, name: copy })).toBeVisible();
  expect(await names(request, ["alphas", "list"], "name")).toContain(copy);
  // Archive asks first, then the copy leaves every list
  await page.getByRole("button", { name: "More about this alpha" }).click();
  await page.getByRole("menuitem", { name: "Archive" }).click();
  const confirm = page.getByRole("dialog", { name: `Archive ${copy}?` });
  await shot(page, "page-archive");
  await confirm.getByRole("button", { name: "Archive" }).click();
  await expect(page).toHaveURL(/\/research\/alphas$/);
  await expect(row(page, "e2e_momentum")).toBeVisible();
  await expect(row(page, copy)).toHaveCount(0);
  expect(await names(request, ["alphas", "list"], "name")).not.toContain(copy);
  // brought back so the end of this file removes it with the others
  expect((await cli(request, ["alphas", "unarchive", copy])).ok()).toBeTruthy();
  expect(outside).toEqual([]);
});

/** Runs `vth` as the agent `bot` does: a process of its own on the server's home (`VT_HOME`), with its id in `VT_BOT_ID`. */
async function asAgent(request: APIRequestContext, bot: string, argv: string[]) {
  const home = ((await (await cli(request, ["config", "show"])).json()).data as { home: string }).home;
  const root = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..");
  const python = [join(root, ".venv", "bin", "python3"), "python3"].find((path) => path === "python3" || existsSync(path)) ?? "python3";
  const env: NodeJS.ProcessEnv = { ...process.env, PYTHONPATH: root, VT_HOME: home, VT_BOT_ID: bot };
  for (const name of ["VT_ALPHAS_DIR", "VT_CONNECTORS"]) delete env[name];
  await promisify(execFile)(python, ["-m", "vector_trading.cli.main", ...argv, "--json"], { cwd: root, env });
}

test("the page says who made the alpha: a person, or the agent that did, also after a person saves it (RA-07)", async ({ page, request }) => {
  await page.goto(`/research/alphas/${DECLARED}`);
  await expect(page.getByText(new RegExp(`alphas/${DECLARED}\\.py, owner you$`))).toBeVisible();
  await shot(page, "owner-you");

  // the chief of staff is the agent that may make an alpha
  const drafted = "e2e_drafted";
  await asAgent(request, "father", ["alphas", "new", drafted, "--template", "momentum"]);
  const { source } = (await (await cli(request, ["alphas", "source", drafted])).json()).data as { source: string };
  const saved = await request.post("/api/v1/cli", { data: { argv: ["alphas", "save", drafted, "-"], stdin: `${source}# read by a person\n` } });
  expect((await saved.json()).ok).toBeTruthy();
  await page.goto(`/research/alphas/${drafted}`);
  await expect(page.getByText(new RegExp(`^Never run, .*alphas/${drafted}\\.py, owner agent Chief of staff$`))).toBeVisible();
  await shot(page, "owner-agent");
});

test("the runs table holds the runs of its period and a period with none offers to widen it", async ({ page }) => {
  await page.goto("/research/alphas/e2e_momentum");
  const runs = page.getByRole("table", { name: "Runs of e2e_momentum" });
  await expect(runs.getByRole("button", { name: /^Open run [0-9a-f]{16}$/ }).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/^\d+ of \d+ runs, last 7 days, newest first$/)).toBeVisible();
  // a custom range before the runs were made holds none of them
  await page.goto("/research/alphas/e2e_momentum?period=custom&from=2020-01-01&to=2020-01-31");
  await expect(page.getByText("No runs in the range 1 Jan 2020 - 31 Jan 2020")).toBeVisible({ timeout: 30_000 });
  await shot(page, "page-period-empty");
  await page.getByRole("button", { name: "Widen the period" }).click();
  await expect(page).toHaveURL(/period=all/);
  await expect(runs.getByRole("button", { name: /^Open run [0-9a-f]{16}$/ }).first()).toBeVisible();
});
