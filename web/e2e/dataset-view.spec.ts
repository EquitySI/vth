import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The dataset page (Table, Chart and SQL) and the Storage panel of the datasets page on a real server with a temporary home.
// The page and the panel call only the server they came from.

const shots = process.env.VT_SHOTS ?? "";
const shot = async (page: Page, name: string) => {
  if (shots) await page.screenshot({ path: `${shots}/${name}.png` });
};

const EXAMPLE = "example_sim";

/** The ids of the datasets on disk. */
async function stored(request: APIRequestContext): Promise<string[]> {
  const listed = await cli(request, ["data", "list"]);
  return ((await listed.json()).data.items as { id: string }[]).map((item) => item.id);
}

/** The names of the alpha files. */
async function alphas(request: APIRequestContext): Promise<string[]> {
  const listed = await cli(request, ["alphas", "list"]);
  return ((await listed.json()).data.items as { name: string }[]).map((item) => item.name);
}

let before: { datasets: string[]; alphas: string[] } | null = null;

/** `examples generate` through the gateway: the examples include a simulated dataset. It is a no-op once they exist. */
async function examples(request: APIRequestContext) {
  before ??= { datasets: await stored(request), alphas: await alphas(request) };
  const made = await cli(request, ["examples", "generate"]);
  expect(made.ok()).toBeTruthy();
  const shown = await cli(request, ["data", "show", EXAMPLE]);
  expect(shown.ok()).toBeTruthy();
}

// The examples leave datasets of ALPHA to HOTEL, bars and demo alphas that the other specs would find in the same home: they go when the file is done.
test.afterAll(async ({ playwright }) => {
  const api = await playwright.request.newContext({ baseURL: process.env.VT_E2E_URL });
  if (before) {
    const kept = before;
    for (const id of (await stored(api)).filter((id) => !kept.datasets.includes(id))) await cli(api, ["data", "delete", id]);
    for (const name of (await alphas(api)).filter((name) => !kept.alphas.includes(name))) await cli(api, ["alphas", "delete", name]);
    // and the bars the examples put in the store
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

test("an example dataset: its Table shows rows, its Chart one symbol, and SQL counts the rows", async ({ page, request }) => {
  test.setTimeout(600_000);
  const outside = watchOutside(page);
  await examples(request);

  await page.goto(`/research/datasets/${EXAMPLE}`);
  await expect(page.getByRole("heading", { level: 1, name: EXAMPLE })).toBeVisible();
  // the header names the venue and the bar size
  await expect(page.getByText(/^synthetic factor-sim, 1d ·/)).toBeVisible();
  await expect(page.getByText("Venue", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("How it was made", { exact: true }).first()).toBeVisible();

  // Table
  const table = page.getByRole("table", { name: "Rows of the dataset" });
  await expect(table).toBeVisible();
  await expect(page.getByText(/^Rows 1 to 50 of [\d,]+\.$/)).toBeVisible();
  expect(await table.locator("tbody tr").count()).toBeGreaterThan(0);
  await shot(page, "dataset-table");

  // Chart: one symbol at a time, in the address
  await page.getByRole("radio", { name: "Chart" }).click();
  await expect(page).toHaveURL(/[?&]view=chart/);
  await expect(page.getByRole("img", { name: /price and volume from/ })).toHaveCount(1);
  await shot(page, "dataset-chart");

  // SQL: the text enters the address on Run, and a reload keeps the view and the text
  await page.getByRole("radio", { name: "SQL" }).click();
  await expect(page).toHaveURL(/[?&]view=sql/);
  const editor = page.getByRole("textbox", { name: "Query" });
  await editor.fill("SELECT count(*) FROM data");
  await expect(page).not.toHaveURL(/[?&]sql=/);
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect(page.getByText(/^1 row in /)).toBeVisible({ timeout: 60_000 });
  const result = page.getByRole("table", { name: "Result of the query" });
  await expect(result.locator("tbody tr")).toHaveCount(1);
  await expect(page).toHaveURL(/[?&]view=sql/);
  await expect(page).toHaveURL(/[?&]sql=/);
  await shot(page, "dataset-sql");

  await page.reload();
  await expect(page).toHaveURL(/[?&]view=sql/);
  await expect(page.getByRole("textbox", { name: "Query" })).toHaveValue("SELECT count(*) FROM data");

  expect(outside).toEqual([]);
});

test("an address names the view and its inputs: a filter and a symbol", async ({ page, request }) => {
  test.setTimeout(600_000);
  await examples(request);
  const shown = await cli(request, ["data", "show", EXAMPLE]);
  const symbols = (await shown.json()).data.symbols as string[];
  expect(symbols.length).toBeGreaterThan(1);
  const [first, second] = symbols;

  await page.goto(`/research/datasets/${EXAMPLE}?symbols=${first}`);
  await expect(page.getByText(/^Rows 1 to \d+ of [\d,]+ matching\.?/)).toBeVisible();
  await page.goto(`/research/datasets/${EXAMPLE}?view=chart&symbol=${second}`);
  await expect(page.getByRole("img", { name: new RegExp(`^${second} price and volume from`) })).toBeVisible();
});

test("a dataset that is not there says so", async ({ page }) => {
  await page.goto("/research/datasets/no_such_dataset");
  await expect(page.getByText(/no_such_dataset/).first()).toBeVisible();
  await expect(page.getByRole("table", { name: "Rows of the dataset" })).toHaveCount(0);
});

// The Data section of Settings is the Storage panel of the datasets page since UX-08f: `/settings?section=data` lands there.
test("Storage: the panel shows the memory line and saves a budget that `config show` then reports", async ({ page, request }) => {
  const outside = watchOutside(page);
  const before = await cli(request, ["config", "show"]);
  expect(before.ok()).toBeTruthy();
  const was = (await before.json()).data.cache_budget_mb as number;

  await page.goto("/research/datasets?panel=storage");
  await expect(page.getByText("Budget per process", { exact: true })).toBeVisible();
  await expect(page.getByText(/^Data in memory: [\d,]+ MB of [\d,]+ MB per process$/)).toBeVisible();
  await shot(page, "settings-data");

  const next = was === 640 ? 641 : 640;
  await page.getByRole("textbox", { name: "Budget per process in MB" }).fill(String(next));
  await page.getByRole("button", { name: "Save budget" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(page.getByText(new RegExp(`MB of ${next} MB per process$`))).toBeVisible();

  const after = await cli(request, ["config", "show"]);
  expect((await after.json()).data.cache_budget_mb).toBe(next);

  // the address keeps the panel
  await page.reload();
  await expect(page.getByText("Budget per process", { exact: true })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Budget per process in MB" })).toHaveValue(String(next));

  await cli(request, ["data", "cache", "set", "--budget-mb", String(was)]);
  expect(outside).toEqual([]);
});
