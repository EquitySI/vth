import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// Runs, Run detail, Compare and Optimize (S-08 to S-11) on the real server of `make web-e2e`: its temporary home holds the
// sample dataset and `sample_momentum`. The runs are made here with `vth backtest`, as a terminal would.

interface Listed {
  items: { id: string; alpha: string; kind: string }[];
}

async function latest(request: APIRequestContext, count: number): Promise<string[]> {
  const out = await (await cli(request, ["runs", "list", "--alpha", "sample_momentum", "--kind", "backtest", "--state", "succeeded", "--page-size", String(count)])).json();
  expect(out.ok, JSON.stringify(out.error)).toBe(true);
  return (out.data as Listed).items.map((row) => row.id);
}

async function backtest(request: APIRequestContext, lookback: number): Promise<string> {
  const out = await (await cli(request, ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "-P", `lookback=${lookback}`])).json();
  expect(out.ok, JSON.stringify(out.error)).toBe(true);
  return (await latest(request, 1))[0] ?? "";
}

/** The Optimize tab of an alpha folds its form under "Run optimize" once the alpha has optimizations: open it if closed. */
async function openTheForm(page: Page) {
  const toggle = page.getByRole("button", { name: "Run optimize" });
  await expect(toggle).toBeVisible({ timeout: 30_000 });
  if ((await toggle.getAttribute("aria-pressed")) !== "true") {
    await toggle.click();
  }
}

test.beforeAll(async ({ request }) => {
  await cli(request, ["data", "sample"]);
  await backtest(request, 10);
  await backtest(request, 15);
});

test("Runs lists the runs of the PC with their metrics line, and two picked runs open Compare with both curves", async ({ page, request }) => {
  const [first, second] = await latest(request, 2);
  expect(first).toBeTruthy();
  expect(second).toBeTruthy();
  await page.goto("/research/runs");
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table).toBeVisible();
  const row = table.getByRole("row").filter({ hasText: first ?? "" });
  await expect(row).toBeVisible();
  await expect(row).toContainText("sample_momentum");
  await expect(row).toContainText("%");

  const compare = page.getByRole("button", { name: /Compare/ });
  await page.getByRole("checkbox", { name: `Select run ${first} for Compare` }).check();
  await expect(compare).toBeDisabled();
  await page.getByRole("checkbox", { name: `Select run ${second} for Compare` }).check();
  await expect(compare).toBeEnabled();
  await compare.click();

  // Compare is a page of its own, with no dialog over the list
  await expect(page).toHaveURL(new RegExp(`/research/runs/compare\\?ids=(${first}(,|%2C)${second}|${second}(,|%2C)${first})$`));
  await expect(page.getByRole("heading", { level: 1, name: "Compare runs" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("Equity, rebased to 1.00")).toBeVisible({ timeout: 30_000 });
  const key = page.getByRole("list", { name: "Runs in this chart" });
  await expect(key).toContainText(first ?? "");
  await expect(key).toContainText(second ?? "");
  await expect(page.getByRole("region", { name: "Metrics of the compared runs, one column per run" })).toBeVisible();
  const slider = page.getByRole("slider", { name: "Values of Equity of the runs" });
  await slider.focus();
  await slider.press("End");
  await expect(page.locator('[aria-live="polite"]').filter({ hasText: first ?? "" }).first()).toContainText(/\d\.\d\d/);
});

test("Runs finds a run with the search, keeps it in the address, and a row menu opens its alpha", async ({ page, request }) => {
  const [first, second] = await latest(request, 2);
  await page.goto("/research/runs");
  const table = page.getByRole("table", { name: "Runs" });
  await expect(table.getByRole("button", { name: `Open run ${second}` })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("searchbox", { name: "Search runs" }).fill(first ?? "");
  await expect(page).toHaveURL(new RegExp(`[?&]query=${first}`));
  await expect(table.getByRole("button", { name: `Open run ${second}` })).toHaveCount(0, { timeout: 30_000 });
  await expect(table.getByRole("button", { name: `Open run ${first}` })).toBeVisible();
  await page.getByRole("button", { name: `Actions of ${first}` }).click();
  await page.getByRole("menuitem", { name: "Open its alpha" }).click();
  await expect(page).toHaveURL(/\/research\/alphas\/sample_momentum$/);
});

test("Runs sorts by a figure from its heading, over every run, with a run without the figure last", async ({ page, request }) => {
  // The order is the server's: read it with the same command, then see the table in it. The run of an alpha that raises has no metrics.
  const source = 'from vector_trading import register_alpha\n\n\n@register_alpha(name="e2e_no_figures")\ndef e2e_no_figures(df):\n    raise ValueError("no figures")\n';
  await request.post("/api/v1/cli", { data: { argv: ["alphas", "save", "e2e_no_figures", "-"], stdin: source } });
  await cli(request, ["backtest", "-a", "e2e_no_figures", "-d", "sample_panel"]);
  // Trades is the first column to go when the window is narrow.
  await page.setViewportSize({ width: 1920, height: 900 });
  const table = page.getByRole("table", { name: "Runs" });
  const drawn = async () => (await table.getByRole("button", { name: /^Open run / }).allTextContents()).map((text) => text.trim());
  for (const [heading, sort, first] of [
    ["Return", "total_return", "desc"],
    ["Sharpe", "sharpe_ratio", "desc"],
    ["MDD", "max_drawdown", "asc"],
    ["Trades", "trades", "desc"],
  ] as const) {
    await page.goto("/research/runs?size=100");
    const cell = table.getByRole("columnheader", { name: new RegExp(`^${heading}`) });
    await expect(cell).toBeVisible({ timeout: 30_000 });
    for (const way of [first, first === "desc" ? "asc" : "desc"]) {
      await cell.getByRole("button").click();
      await expect.poll(() => [new URL(page.url()).searchParams.get("sort"), new URL(page.url()).searchParams.get("dir")]).toEqual([sort, way === "desc" ? "desc" : null]);
      await expect(cell).toHaveAttribute("aria-sort", way === "desc" ? "descending" : "ascending");
      const answer = await (await cli(request, ["runs", "list", "--sort", sort, ...(way === "asc" ? ["--asc"] : []), "--page-size", "100"])).json();
      const rows = (answer.data as { items: { id: string; metrics: Record<string, number | null> | null }[] }).items;
      const values = rows.map((row) => row.metrics?.[sort] ?? null);
      const known = values.filter((value): value is number => value !== null);
      expect(known.length).toBeGreaterThan(1);
      expect(values).toEqual([...[...known].sort((a, b) => (way === "asc" ? a - b : b - a)), ...values.slice(known.length).map(() => null)]);
      expect(values.at(-1)).toBeNull();
      await expect.poll(drawn).toEqual(rows.map((row) => row.id));
    }
  }
  await cli(request, ["alphas", "delete", "e2e_no_figures"]);
});

test("Compare says an optimization has no equity curve, leaves it out and compares the backtests (QA-04 BUG-14)", async ({ page, request }) => {
  const made = await (await cli(request, ["optimize", "-a", "sample_momentum", "-d", "sample_panel", "--grid", "lookback=[10,15]"])).json();
  expect(made.ok, JSON.stringify(made.error)).toBe(true);
  const listed = await (await cli(request, ["runs", "list", "--alpha", "sample_momentum", "--kind", "optimization", "--state", "succeeded", "--page-size", "1"])).json();
  expect(listed.ok, JSON.stringify(listed.error)).toBe(true);
  const optimization = (listed.data as Listed).items[0]?.id ?? "";
  expect(optimization).toBeTruthy();
  const [first, second] = await latest(request, 2);

  await page.goto("/research/runs");
  await page.getByRole("checkbox", { name: `Select run ${optimization} for Compare` }).check();
  await page.getByRole("checkbox", { name: `Select run ${first} for Compare` }).check();
  await page.getByRole("button", { name: /Compare/ }).click();

  // One backtest and one optimization: the sentence, and no empty line.
  await expect(page.getByText(`Run ${optimization} is an optimization`)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/An optimization has no equity curve/)).toBeVisible();
  await expect(page.getByText(/ends at -/)).toHaveCount(0);

  // Two backtests and the optimization: the backtests are drawn, the optimization is named. A link to the list that names
  // runs, as an earlier build wrote it, opens the page.
  await page.goto(`/research/runs?compare=${[first, optimization, second].join(",")}`);
  await expect(page).toHaveURL(/\/research\/runs\/compare\?ids=/);
  await expect(page.getByText(/An optimization has no equity curve/)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Equity, rebased to 1.00")).toBeVisible();
  const key = page.getByRole("list", { name: "Runs in this chart" });
  await expect(key).toContainText(first ?? "");
  await expect(key).toContainText(second ?? "");
  await expect(key).not.toContainText(optimization);
});

test("Run detail shows the metrics line and the values under the pointer of its curves", async ({ page, request }) => {
  const [id] = await latest(request, 1);
  await page.goto(`/research/runs/${id}`);
  const line = page.getByRole("group", { name: `Result of ${id}` });
  await expect(line).toBeVisible({ timeout: 30_000 });
  await expect(line).toContainText("%");
  const slider = page.getByRole("slider", { name: `Values of Run ${id}` });
  await expect(slider).toBeVisible({ timeout: 30_000 });
  await slider.focus();
  await slider.press("End");
  await expect(page.getByRole("group", { name: "Picked point" })).toContainText("%");
  await expect(page.getByRole("region", { name: "Trades" })).toBeVisible();
});

test("Optimize shows the combination count the server gives for the grid", async ({ page }) => {
  await page.goto("/research/alphas/sample_momentum?tab=optimize");
  await openTheForm(page);
  const start = page.getByRole("button", { name: "Start", exact: true });
  await expect(start).toBeVisible({ timeout: 30_000 });
  await page.getByRole("radiogroup", { name: "How to search lookback" }).getByRole("radio", { name: "List" }).click();
  await page.getByLabel("Values of lookback").fill("10, 15, 20");
  await expect(page.getByText("3 combinations", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(start).toBeEnabled({ timeout: 30_000 });
});

test("deleting a run asks first, and the run is gone from `runs list`", async ({ page, request }) => {
  const id = await backtest(request, 7);
  await page.goto(`/research/runs/${id}`);
  await expect(page.getByRole("group", { name: `Result of ${id}` })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /^Delete/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText(id);
  await dialog.getByRole("button", { name: "Delete run" }).click();
  await expect(page).toHaveURL(/\/runs$/);
  const after = await latest(request, 50);
  expect(after).not.toContain(id);
});
