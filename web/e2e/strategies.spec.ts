import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import { cli } from "./cli";

// Strategies (S-39 to S-41) on a real server with a temporary home: the examples are generated through the `cli` helper, a
// strategy of two example alphas is built in /strategies/new (Correlation, Combine, the holdout, Save), and the list and the
// detail show it: the list as a dense table with Filter, Columns, a row menu, a footer and its period, and the detail with
// Start paper (simulated). The Returns view reads two backtests of one symbol, the code method of the Combine step checks a
// method without running it, the Returns view of two alphas of one symbol is combined walk-forward and read in Results, and the
// Run section of a sandbox account of the bundled `fake` connector shows what runs and the five-step change with each gate as
// numbers. The screens call only the server they came from; no venue is reached.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

/** The page beside the menu, or one part of it, whole, at a desktop width and at 1024 px. */
async function shotPage(page: Page, name: string, part: Locator = page.getByRole("main").last()) {
  if (!shots) return;
  const size = page.viewportSize();
  for (const width of [1440, 1024]) {
    await page.setViewportSize({ width, height: 2000 });
    await part.screenshot({ path: `${shots}/${name}-${width}.png` });
  }
  if (size) await page.setViewportSize(size);
}

const DATASET = "example_sim";
const PROFILE = "sim_perp_example";
const ALPHAS = ["demo_momentum", "demo_reversion"];
const NAME = "e2e_blend";
/** The one symbol both alphas are backtested on for the Returns view. */
const TARGET = "ALPHA";
/** Two alphas that trade a symbol on its own; the example ones rank the symbols, so they hold nothing of one alone. */
const SINGLES = ["e2e_follow", "e2e_revert"];
const singleSource = (name: string) => `from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="${name}", description="One symbol against its mean")
def ${name}(df: DataFrame, window: int = ${name === "e2e_follow" ? 40 : 5}) -> Series:
    close, mean = df["close"], ta.ts_ema(df["close"], span=window)
    return ${name === "e2e_follow" ? "(close > mean) * 1.0 - (close < mean) * 1.0" : "(close < mean) * 1.0 - (close > mean) * 1.0"}
`;
const RUN_ACCOUNT = "fake:e2e-run";
const CREDENTIALS = JSON.stringify({ api_key: "fake-value", api_secret: "fake-value" });

/** A command through the gateway whose answer must be ok. */
async function ok(request: APIRequestContext, argv: string[], stdin?: string): Promise<Record<string, unknown>> {
  const out = await (stdin === undefined ? await cli(request, argv) : await request.post("/api/v1/cli", { data: { argv, stdin } })).json();
  expect(out.ok, JSON.stringify(out.error)).toBe(true);
  return out.data as Record<string, unknown>;
}

const quietly = (request: APIRequestContext, argv: string[]) => cli(request, argv).catch(() => undefined);

/** The ids of the datasets on disk and the names of the alpha files, taken before the examples are made. */
let before: { datasets: string[]; alphas: string[] } | null = null;

async function stored(request: APIRequestContext) {
  return {
    datasets: ((await ok(request, ["data", "list"])).items as { id: string }[]).map((item) => item.id),
    alphas: ((await ok(request, ["alphas", "list"])).items as { name: string }[]).map((item) => item.name),
  };
}

test.beforeAll(async ({ request }) => {
  // Generating the examples runs their backtests: on a busy machine that takes longer than a hook's default minute.
  test.setTimeout(600_000);
  before = await stored(request);
  // A run of the examples before this file (the dataset spec) leaves its marker and takes the data away: --force makes them again.
  await ok(request, ["examples", "generate", "--force"]);
});

// The examples leave a dataset, demo alphas, bots and a department that the other specs would find in the same home: they go when the file is done.
test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  await quietly(api, ["connectors", "remove", RUN_ACCOUNT, "--yes"]);
  for (const bot of ["demo-researcher", "demo-backtester", "demo-risk"]) await quietly(api, ["bots", "delete", bot, "--purge"]);
  await quietly(api, ["departments", "delete", "research", "--force"]);
  if (before) {
    const kept = before;
    const now = await stored(api);
    for (const id of now.datasets.filter((id) => !kept.datasets.includes(id))) await quietly(api, ["data", "delete", id]);
    for (const name of now.alphas.filter((name) => !kept.alphas.includes(name))) await quietly(api, ["alphas", "delete", name]);
    await quietly(api, ["ohlcv", "delete", "--sources", "synthetic", "--markets", "factor-sim"]);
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

/** A Select is a listbox: open it, then pick the option (its name starts with the value, then its detail). */
async function choose(page: Page, label: RegExp, option: string) {
  await page.getByRole("combobox", { name: label }).click();
  await page.getByRole("option", { name: new RegExp(`^${option}\\b`) }).click();
}

test("build a strategy of two example alphas, run Correlation and Combine, look at the holdout, save it; the list and the detail show it", async ({ page, request }) => {
  test.setTimeout(300_000);
  const outside = watchOutside(page);

  // Nothing is saved yet: the list says so.
  expect(((await ok(request, ["strategies", "list"])).items as unknown[]).length).toBe(0);
  await page.goto("/research/strategies");
  await expect(page.getByText("No strategies yet")).toBeVisible();
  await shot(page, "strategies-list-empty");
  await page.getByRole("button", { name: "New strategy" }).first().click();
  await expect(page).toHaveURL(/\/strategies\/new$/);

  // Candidates: the dataset and the profile, then a tick on each alpha.
  // The list shows the alphas that ran on the chosen dataset, and other specs leave datasets of their own: choose first.
  await expect(page.getByRole("combobox", { name: /^Dataset/ })).toBeVisible({ timeout: 60_000 });
  await choose(page, /^Dataset/, DATASET);
  await choose(page, /^Profile/, PROFILE);
  await expect(page.getByRole("checkbox", { name: `Tick ${ALPHAS[0]}` })).toBeVisible({ timeout: 60_000 });
  for (const alpha of ALPHAS) await page.getByRole("checkbox", { name: `Tick ${alpha}` }).check();
  await expect(page.getByText("2 of 40 ticked")).toBeVisible();
  await shot(page, "strategy-builder-candidates");
  await page.getByRole("button", { name: "Check correlation" }).click();

  // Correlation: one job, then the matrix and the outcome of each candidate.
  await expect(page.getByLabel("Outcome of each candidate")).toBeVisible({ timeout: 300_000 });
  await expect(page).toHaveURL(/step=correlation/);
  await expect(page).toHaveURL(new RegExp(`candidates=${ALPHAS.join(",")}`));
  await shot(page, "strategy-builder-correlation");
  await page.getByRole("button", { name: "Continue to Combine" }).click();

  // Combine: two members need a cap of 0.50 or more (the page says so), then Fit.
  await expect(page.getByText("2 members kept")).toBeVisible();
  await expect(page.getByText(/2 members: a cap of 0.50 or more/)).toBeVisible();
  await page.getByRole("textbox", { name: "Cap per member" }).fill("0.6");
  await shot(page, "strategy-builder-combine");
  await page.getByRole("button", { name: "Fit", exact: true }).click();
  await expect(page.getByRole("progressbar", { name: /Fit of 2 candidates/ })).toBeVisible({ timeout: 60_000 });

  // Results: the fit moves the view to its run.
  await expect(page).toHaveURL(/step=results&.*fit=[0-9a-f]{8,}/, { timeout: 600_000 });
  await expect(page.getByText("Not looked at")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByRole("table", { name: /Metrics/ }).first()).toBeVisible();
  const run = new URL(page.url()).searchParams.get("fit") ?? "";
  expect(run).toMatch(/^[0-9a-f]{8,}$/);
  await shot(page, "strategy-builder-results");

  // The holdout asks first; the look is recorded once.
  await page.getByRole("button", { name: "Look at the holdout" }).click();
  const confirm = page.getByRole("dialog", { name: "Look at the holdout?" });
  await expect(confirm.getByText(/You can look once/)).toBeVisible();
  await shot(page, "strategy-builder-holdout-confirm");
  await confirm.getByRole("button", { name: "Look once" }).click();
  await expect(page.getByRole("table", { name: "Metrics of the holdout beside the design period" })).toBeVisible({ timeout: 300_000 });
  // Its equity beside equal weight stands above the table.
  await expect(page.getByRole("img", { name: /^Holdout equity against equal weight: Holdout ends at / })).toBeVisible({ timeout: 60_000 });
  // The card alone: the one above it names who looked.
  const card = page.locator("div").filter({ has: page.getByRole("heading", { name: "Holdout result" }) }).filter({ has: page.getByRole("img", { name: /^Holdout equity/ }) });
  await shotPage(page, "holdout-equity", card.last());
  await expect(page.getByRole("button", { name: "Looked at" })).toBeDisabled();
  const looks = await cli(request, ["runs", "list", "--kind", "strategy_holdout", "--page-size", "50"]);
  expect(((await looks.json()).data.items as unknown[]).length).toBe(1);

  // Save: a name by the rule, a note, then the new version opens.
  await page.getByRole("button", { name: "Save as strategy" }).click();
  const dialog = page.getByRole("dialog", { name: "Save as a strategy" });
  await dialog.getByRole("textbox", { name: "Name" }).fill(NAME);
  await dialog.getByRole("textbox", { name: "Note" }).fill("two demo alphas");
  await shot(page, "strategy-builder-save");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(page).toHaveURL(new RegExp(`/research/strategies/${NAME}\\?version=1$`), { timeout: 60_000 });
  await expect(page.getByRole("heading", { name: `${NAME}@1` })).toBeVisible();

  // The server has it as version 1 of the fit that was shown.
  const saved = await ok(request, ["strategies", "show", NAME]);
  expect((saved.version as { version: number; fit_run: string; note: string }).version).toBe(1);
  expect((saved.version as { fit_run: string }).fit_run).toBe(run);
  expect((saved.version as { note: string }).note).toBe("two demo alphas");

  // /strategies lists it in a dense table, with its latest fit inside the period (the last 7 days); wide enough for
  // every column.
  await page.setViewportSize({ width: 2400, height: 900 });
  const listed: string[][] = [];
  page.on("request", (call) => {
    if (call.method() === "POST" && call.url().endsWith("/api/v1/cli")) {
      const argv = (call.postDataJSON() as { argv?: string[] } | null)?.argv ?? [];
      if (argv[0] === "strategies" && argv[1] === "list") listed.push(argv);
    }
  });
  await page.goto("/research/strategies");
  const table = page.getByRole("table", { name: "Strategies" });
  const row = table.locator("tbody tr").filter({ hasText: NAME });
  await expect(page.getByRole("button", { name: new RegExp(`^${NAME}`) })).toBeVisible();
  await expect(row).toContainText(`@1: 2 members, equal weight, ${DATASET} 1d, ${PROFILE}`);
  await expect(row).toContainText("No account, no paper session");
  expect(listed[0]?.slice(0, 3)).toEqual(["strategies", "list", "--since"]);
  await expect(page.getByRole("group", { name: "Pages" })).toContainText("Rows 1 to 1 of 1");
  await shot(page, "strategies-list");
  // Filter: Show the strategies that run on an account or paper; this one does not.
  await page.getByRole("button", { name: "Filter", exact: true }).click();
  await page.getByRole("menuitemcheckbox", { name: "Runs on an account or paper" }).click();
  await expect(page).toHaveURL(/flag=running/);
  await expect(page.getByText("No strategy matches")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters" }).first().click();
  await expect(row).toBeVisible();
  await expect(page).not.toHaveURL(/flag=/);
  // Columns hides one, and the row menu opens where it runs.
  await page.getByRole("button", { name: /^Columns/ }).click();
  await page.getByRole("menuitemcheckbox", { name: "Runs on" }).click();
  await page.keyboard.press("Escape");
  await expect(table.getByRole("columnheader", { name: /^Runs on/ })).toHaveCount(0);
  await page.getByRole("button", { name: `Actions of ${NAME}` }).click();
  await page.getByRole("menuitem", { name: "Where it runs" }).click();
  await expect(page).toHaveURL(new RegExp(`/research/strategies/${NAME}\\?view=runs$`));
  // A period with no fit says so and widens.
  await page.goto("/research/strategies?period=custom&from=2020-01-01&to=2020-01-31");
  await expect(page.getByText("No fits in the range 1 Jan 2020 - 31 Jan 2020")).toBeVisible();
  await shot(page, "strategies-list-no-fit");
  await page.getByRole("button", { name: "Widen the period" }).click();
  await expect(page).toHaveURL(/period=/);
  await page.goto("/research/strategies");
  await page.getByRole("searchbox", { name: "Search strategies" }).fill("e2e");
  await expect(page).toHaveURL(/\/strategies\?q=e2e$/);

  // Its detail shows version 1 with its members, in each of the four views.
  await page.getByRole("button", { name: new RegExp(`^${NAME}`) }).click();
  await expect(page).toHaveURL(new RegExp(`/research/strategies/${NAME}$`));
  await expect(page.getByRole("heading", { name: `${NAME}@1` })).toBeVisible();
  await expect(page.getByRole("table", { name: "Metrics of the holdout beside the design period" })).toBeVisible({ timeout: 60_000 });
  await shot(page, "strategy-detail-results");
  await page.getByRole("tab", { name: /Members/ }).click();
  await expect(page).toHaveURL(/view=members/);
  const members = page.getByRole("table", { name: `Members and candidates of ${NAME}@1` });
  for (const alpha of ALPHAS) await expect(members.getByText(alpha)).toBeVisible();
  await shot(page, "strategy-detail-members");
  await page.getByRole("tab", { name: /Versions/ }).click();
  await expect(page.getByRole("table", { name: `Versions of ${NAME}, newest first` })).toBeVisible();
  await shot(page, "strategy-detail-versions");
  await page.getByRole("tab", { name: /Runs/ }).click();
  await expect(page.getByText(`No account runs a version of ${NAME}.`)).toBeVisible();
  await expect(page.getByText(`No paper session has run ${NAME}.`)).toBeVisible();
  await shot(page, "strategy-detail-runs");
  expect(outside).toEqual([]);
});

test("a second version: Refit opens the builder's results with a fit of the version, and Reproduce runs one job", async ({ page, request }) => {
  test.setTimeout(300_000);
  await page.goto(`/research/strategies/${NAME}?view=versions`);
  await expect(page.getByRole("heading", { name: `${NAME}@1` })).toBeVisible({ timeout: 60_000 });

  await page.getByRole("button", { name: /^Reproduce/ }).click();
  await expect(page.getByText(/^Reproduced .* on engine /)).toBeVisible({ timeout: 600_000 });
  const shown = await ok(request, ["strategies", "show", NAME]);
  expect((shown.reproduced as { ok: boolean }).ok).toBe(true);

  // Start paper: simulated, the gates passed once the largest order is given. Cancel: a session would keep running on
  // this server after the file.
  await page.getByRole("button", { name: `Start paper with ${NAME}@1` }).click();
  const paper = page.getByRole("dialog", { name: `Start paper: ${NAME}@1` });
  await expect(paper.getByText("Simulated", { exact: true })).toBeVisible();
  await paper.getByRole("textbox", { name: /Largest order/ }).fill("1000");
  await expect(paper.getByText("largest order 1000")).toBeVisible();
  await expect(paper.getByRole("button", { name: "Start paper" })).toBeEnabled();
  await shot(page, "strategy-detail-start-paper");
  await paper.getByRole("button", { name: "Cancel" }).click();
  await expect(paper).toHaveCount(0);

  await page.getByRole("button", { name: /^Refit/ }).click();
  const dialog = page.getByRole("dialog", { name: `Refit ${NAME}@1` });
  await expect(dialog.getByRole("textbox", { name: "Data up to" })).toHaveValue(/^\d{4}-\d{2}-\d{2}$/);
  await dialog.getByRole("button", { name: "Refit" }).click();
  await expect(page).toHaveURL(/\/strategies\/new\?step=results&.*fit=[0-9a-f]{8,}/, { timeout: 600_000 });
  await expect(page.getByRole("button", { name: "Save as strategy" })).toBeVisible({ timeout: 120_000 });
  await shot(page, "strategy-builder-refit-results");
});

/** The argv of every command the page sends to the gateway, with the text it sends on stdin. */
function watchCommands(page: Page): { argv: string[]; stdin: string | null }[] {
  const sent: { argv: string[]; stdin: string | null }[] = [];
  page.on("request", (call) => {
    if (call.method() === "POST" && call.url().endsWith("/api/v1/cli")) sent.push(call.postDataJSON() as { argv: string[]; stdin: string | null });
  });
  return sent;
}

test("the Returns view reads one backtest of the target per alpha, says it is research only, and refuses an alpha of another target", async ({ page, request }) => {
  test.setTimeout(300_000);
  const outside = watchOutside(page);
  const sent = watchCommands(page);
  for (const alpha of ALPHAS) await ok(request, ["backtest", "--alpha", alpha, "--dataset", DATASET, "--symbols", TARGET]);

  await page.goto(`/research/strategies/new?candidates=${ALPHAS.join(",")}&mode=returns&target=${TARGET}`);
  await expect(page.getByRole("radio", { name: "Returns view" })).toBeChecked({ timeout: 60_000 });
  await expect(page.getByRole("button", { name: /^Target symbol/ })).toContainText(TARGET);
  await shot(page, "strategy-builder-returns-setup");
  await page.getByRole("button", { name: "Show returns" }).click();
  const table = page.getByRole("table", { name: "Candidates of the Returns view" });
  await expect(table).toBeVisible({ timeout: 120_000 });
  for (const alpha of ALPHAS) await expect(table.getByText(alpha)).toBeVisible();
  await expect(page.getByText("No profile and no combined weights. Research only. Cannot run on an account.")).toHaveCount(2);
  await expect(page.getByText(/^Each return is the candidate's own backtest equity, net of the fees and slippage/)).toBeVisible();
  await expect(page.getByText(new RegExp(`^${TARGET}, ${DATASET}, .+ shared days$`))).toBeVisible();
  await expect(page.getByRole("region", { name: "Correlation of the candidates, every shared day" })).toBeVisible();
  await shot(page, "strategy-builder-returns-ready");
  expect(sent.map((call) => call.argv).filter((argv) => argv[1] === "returns")).toEqual([["strategies", "returns", "--target", TARGET, "--candidates", ALPHAS.join(",")]]);

  // demo_trend only ran on the whole dataset: the refusal names it and says what to do.
  await page.goto(`/research/strategies/new?candidates=${ALPHAS[0]},demo_trend&mode=returns&target=${TARGET}`);
  await page.getByRole("button", { name: "Show returns" }).click();
  await expect(page.getByText("The candidates trade different targets")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText(/^demo_trend has no backtest of ALPHA alone/)).toBeVisible();
  await expect(page.getByText("Backtest each candidate on the target alone: a Returns view takes one symbol.")).toBeVisible();
  await shot(page, "strategy-builder-returns-refused");
  // Nothing was saved, fitted or assigned by the view.
  expect(sent.map((call) => call.argv).filter((argv) => argv[0] === "strategies" && ["save", "fit", "assign"].includes(argv[1] ?? ""))).toEqual([]);
  expect(outside).toEqual([]);
});

test("a Returns view is combined and read in Results, a refusal stays in Combine, and a strategy is made from it", async ({ page, request }) => {
  test.setTimeout(300_000);
  const outside = watchOutside(page);
  const sent = watchCommands(page);
  for (const alpha of SINGLES) {
    await ok(request, ["alphas", "save", alpha, "-"], singleSource(alpha));
    await ok(request, ["backtest", "--alpha", alpha, "--dataset", DATASET, "--symbols", TARGET]);
  }
  const steps = page.getByRole("navigation", { name: "Steps of the builder" });

  await page.goto(`/research/strategies/new?step=results&candidates=${SINGLES.join(",")}&mode=returns&target=${TARGET}`);
  await expect(page.getByText("Combine the returns first")).toBeVisible({ timeout: 60_000 });
  await expect(steps.getByRole("button", { name: "Correlation Shown with the returns" })).toBeDisabled();
  await page.getByRole("button", { name: "Go to Combine" }).click();

  // Two candidates cannot hold the default cap of 0.20: the refusal and what to do stand in this step.
  await page.getByRole("button", { name: "Combine the returns" }).click();
  await expect(page.getByText("The weights were refused")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText(/a cap of 0\.2 needs at least 5/)).toBeVisible();
  await expect(page).toHaveURL(/step=combine/);
  await shotPage(page, "returns-combine-refused");

  await page.getByRole("textbox", { name: "Cap per member" }).fill("0.6");
  for (const [method, label] of [["equal", "Equal weight"], ["inverse_vol", "Inverse volatility"], ["risk_parity", "Risk parity"]] as const) {
    if (method !== "equal") {
      await steps.getByRole("button", { name: /^Combine/ }).click();
      await page.getByRole("combobox", { name: "Method" }).click();
      await page.getByRole("option", { name: new RegExp(`^${label}`) }).click();
      // Another method: the result of the one before is gone.
      await steps.getByRole("button", { name: /^Results/ }).click();
      await expect(page.getByText("Combine the returns first")).toBeVisible();
      await page.getByRole("button", { name: "Go to Combine" }).click();
    }
    await shotPage(page, `returns-combine-${method}`);
    await page.getByRole("button", { name: "Combine the returns" }).click();
    await expect(page.getByRole("table", { name: "Figures of the combination" })).toBeVisible({ timeout: 120_000 });
    await expect(page.getByRole("img", { name: /^Combined equity against equal weight: / })).toBeVisible();
    await expect(page.getByRole("img", { name: /^Drawdown of the combination: / })).toBeVisible();
    await expect(page.getByRole("table", { name: "Folds of the combination" }).getByRole("row").nth(1)).toContainText(label);
    await expect(page.getByRole("table", { name: "Weights for the next days" })).toContainText("%");
    await expect(page.getByText("Net of the fees and slippage of each candidate's own backtest.")).toBeVisible();
    await shotPage(page, `returns-results-${method}`);
  }
  const limits = ["--cap", "0.6", "--floor", "0.01", "--max-change", "0.1"];
  expect(sent.map((call) => call.argv).filter((argv) => argv[1] === "returns" && argv.includes("0.6"))).toEqual(
    ["equal", "inverse_vol", "risk_parity"].map((method) => ["strategies", "returns", "--target", TARGET, "--candidates", SINGLES.join(","), "--method", method, ...limits]),
  );

  await expect(page.getByText("A Returns view is not saved and cannot run on an account. A strategy needs a profile for its fees, slippage and gates.")).toBeVisible();
  await page.getByRole("button", { name: "Make a strategy from this" }).click();
  await expect(page.getByRole("radio", { name: "Strategy" })).toBeChecked();
  await expect(page).toHaveURL(new RegExp(`candidates=${SINGLES.join(",")}`));
  await expect(page).not.toHaveURL(/mode=returns/);
  await expect(page.getByRole("button", { name: "Check correlation" })).toBeEnabled();
  expect(sent.map((call) => call.argv).filter((argv) => argv[0] === "strategies" && ["save", "fit", "assign"].includes(argv[1] ?? ""))).toEqual([]);
  expect(outside).toEqual([]);
});

test("the Combine step offers the built-ins, a plugin that cannot be chosen, a read-only Advanced fold, and a code method that is only checked", async ({ page }) => {
  test.setTimeout(300_000);
  const outside = watchOutside(page);
  const sent = watchCommands(page);
  await page.goto(`/research/strategies/new?step=combine&dataset=${DATASET}&profile=${PROFILE}&candidates=${ALPHAS[0]}`);
  await expect(page.getByRole("radio", { name: "Built-in" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByRole("radio", { name: "Plugin" })).toBeDisabled();
  await expect(page.getByText("Plugin: Not available yet")).toBeVisible();
  const fold = page.getByRole("button", { name: /^Advanced: defaults used/ });
  await expect(fold).toHaveAttribute("aria-expanded", "false");
  await fold.click();
  await expect(page.getByText(/^\d+ days, rolling$/)).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Training window" })).toHaveCount(0);
  await shot(page, "strategy-builder-method");

  // The earlier page of a code method opens the builder.
  await page.goto("/research/strategies/method");
  await expect(page).toHaveURL(/\/research\/strategies\/new$/);

  // The code method sits in the Combine step of two candidates: a template, the Editor, Params and Sample check tabs.
  await page.goto(`/research/strategies/new?step=combine&dataset=${DATASET}&profile=${PROFILE}&candidates=${ALPHAS.join(",")}`);
  const code = page.getByRole("radio", { name: "Code" });
  await expect(code).toBeEnabled({ timeout: 120_000 });
  await code.click();
  await expect(page.getByText("Blocked: sandbox and D-124 not decided")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Template" })).toContainText("Equal weight with floor", { timeout: 60_000 });
  await expect(page.getByRole("button", { name: "Fit", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await page.getByRole("button", { name: "Check", exact: true }).click();
  await expect(page.getByText("The check passed")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("tab", { name: "Params" }).click();
  await expect(page.getByRole("table", { name: "Parameters of the method" })).toBeVisible();
  await page.getByRole("tab", { name: "Sample check" }).click();
  await expect(page.getByText("The sample check is check only")).toBeVisible();
  await shot(page, "code-method-passed");

  await page.getByRole("tab", { name: "Editor" }).click();
  const editor = page.getByRole("textbox", { name: "Code of the method" });
  const source = `import os\n${await editor.inputValue()}`;
  await editor.fill(source);
  await expect(page.getByText("The result is out of date")).toBeVisible();
  await page.getByRole("button", { name: "Check", exact: true }).click();
  const problems = page.getByRole("table", { name: "Problems" });
  // The Rule column folds away at this width; the row still names its rule.
  await expect(problems.getByText("1:1")).toBeVisible({ timeout: 60_000 });
  await expect(problems).toContainText("banned-import");
  await expect(page.getByText(/^1 error and/)).toBeVisible();
  await shot(page, "code-method-problems");
  // The source went to method-check on stdin, and to no other command.
  const checks = sent.filter((call) => call.argv[0] === "strategies" && call.argv[1] === "method-check");
  expect(checks.map((call) => call.argv)).toEqual([["strategies", "method-check", "-"], ["strategies", "method-check", "-"]]);
  expect(checks[1]?.stdin).toBe(source);
  expect(sent.filter((call) => call.stdin !== null && call.stdin !== undefined && !(call.argv[1] === "method-check"))).toEqual([]);
  expect(outside).toEqual([]);
});

test("the Run section of a sandbox account: nothing runs, then the five steps show each gate as numbers and nothing skips them", async ({ page, request }) => {
  test.setTimeout(300_000);
  const outside = watchOutside(page);
  const sent = watchCommands(page);
  await quietly(request, ["connectors", "remove", RUN_ACCOUNT, "--yes"]);
  await ok(request, ["connectors", "add", "fake", "--account", "e2e-run", "--fields-file", "-"], CREDENTIALS);
  await ok(request, ["connectors", "auth", RUN_ACCOUNT, "--fields-file", "-"], CREDENTIALS);

  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto(`/live/accounts?account=${RUN_ACCOUNT}`);
  await expect(page.getByRole("heading", { name: "Run", exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Nothing runs on this account")).toBeVisible({ timeout: 60_000 });
  await shot(page, "run-slot-empty");
  await page.getByRole("button", { name: "Choose what to run" }).click();
  await expect(page).toHaveURL(/run=change/);
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: `Change what runs on ${RUN_ACCOUNT}` })).toBeVisible();
  await expect(dialog.getByRole("radio", { name: /^Portfolio/ })).toBeVisible();
  await dialog.getByRole("radio", { name: "Strategy", exact: true }).click();
  await shot(page, "run-slot-change-source");
  await dialog.getByRole("button", { name: "Next", exact: true }).click();
  await dialog.getByRole("button", { name: /^Choose a strategy/ }).click();
  await page.getByRole("option", { name: new RegExp(`^${NAME}@`) }).first().click();
  await shot(page, "run-slot-change-pick");
  await dialog.getByRole("button", { name: "Next", exact: true }).click();
  await dialog.getByRole("button", { name: "Next", exact: true }).click();

  // Mode: the sandbox needs Reproduce (the second test ran it) and 14 paper days, which no live feed gave here: Live is locked.
  // Paper sends no order and needs no gate, so the next step is open.
  await expect(dialog.getByText("Live is locked")).toBeVisible();
  await expect(dialog.getByRole("radio", { name: "Live" })).toBeDisabled();
  await expect(dialog.getByRole("radio", { name: "Paper" })).toBeChecked();
  const gates = dialog.getByRole("table", { name: "Gates of the pick" });
  await expect(gates.getByText("0 of 14 days")).toBeVisible();
  await expect(gates.getByText("Reproduced", { exact: true })).toBeVisible();
  await expect(gates.getByText("Not started")).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Next", exact: true })).toBeEnabled();
  await shot(page, "run-slot-change-mode-locked");
  // No control skips a gate, and no command was sent with one.
  await expect(dialog.getByRole("checkbox")).toHaveCount(0);
  await expect(dialog.getByText(/no gates/i)).toHaveCount(0);
  const argvs = sent.map((call) => call.argv);
  expect(argvs.filter((argv) => argv.includes("--no-gates"))).toEqual([]);
  expect(argvs.filter((argv) => argv[0] === "strategies" && (argv[1] === "assign" || argv[1] === "unassign"))).toEqual([]);
  expect(argvs.some((argv) => argv[0] === "live" && argv[1] === "slot" && argv[2] === RUN_ACCOUNT)).toBe(true);
  expect(outside).toEqual([]);
});
