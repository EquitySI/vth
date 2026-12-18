import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// Strategies (S-39 to S-41) on a real server with a temporary home: the examples are generated through the `cli` helper, a
// strategy of two example alphas is built in /strategies/new (Correlation, Combine, the holdout, Save), and the list and the
// detail show it. The screens call only the server they came from.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const DATASET = "example_sim";
const PROFILE = "binance_perp";
const ALPHAS = ["demo_momentum", "demo_reversion"];
const NAME = "e2e_blend";

/** A command through the gateway whose answer must be ok. */
async function ok(request: APIRequestContext, argv: string[]): Promise<Record<string, unknown>> {
  const out = await (await cli(request, argv)).json();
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
  before = await stored(request);
  // A run of the examples before this file (the dataset spec) leaves its marker and takes the data away: --force makes them again.
  await ok(request, ["examples", "generate", "--force"]);
});

// The examples leave a dataset, demo alphas, bots and a department that the other specs would find in the same home: they go when the file is done.
test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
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
  await page.getByRole("button", { name: "New strategy" }).click();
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
  await confirm.getByRole("button", { name: "Look at the holdout" }).click();
  await expect(page.getByRole("table", { name: "Metrics of the holdout" })).toBeVisible({ timeout: 300_000 });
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

  // /strategies lists it.
  await page.goto("/research/strategies");
  await expect(page.getByRole("button", { name: new RegExp(`^${NAME}`) })).toBeVisible();
  await expect(page.getByText(`@1: 2 members, equal weight, ${DATASET} 1d, ${PROFILE}`)).toBeVisible();
  await expect(page.getByText("No account, no paper session")).toBeVisible();
  await shot(page, "strategies-list");
  await page.getByRole("searchbox", { name: "Search strategies" }).fill("e2e");
  await expect(page).toHaveURL(/\/strategies\?q=e2e$/);

  // Its detail shows version 1 with its members, in each of the four views.
  await page.getByRole("button", { name: new RegExp(`^${NAME}`) }).click();
  await expect(page).toHaveURL(new RegExp(`/research/strategies/${NAME}$`));
  await expect(page.getByRole("heading", { name: `${NAME}@1` })).toBeVisible();
  await expect(page.getByRole("table", { name: "Metrics of the holdout" })).toBeVisible({ timeout: 60_000 });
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

  await page.getByRole("button", { name: /^Refit/ }).click();
  const dialog = page.getByRole("dialog", { name: `Refit ${NAME}@1` });
  await expect(dialog.getByRole("textbox", { name: "Data up to" })).toHaveValue(/^\d{4}-\d{2}-\d{2}$/);
  await dialog.getByRole("button", { name: "Refit" }).click();
  await expect(page).toHaveURL(/\/strategies\/new\?step=results&.*fit=[0-9a-f]{8,}/, { timeout: 600_000 });
  await expect(page.getByRole("button", { name: "Save as strategy" })).toBeVisible({ timeout: 120_000 });
  await shot(page, "strategy-builder-refit-results");
});
