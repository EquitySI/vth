import { expect, test, type Page } from "@playwright/test";

/**
 * The URL tree on a real `vth serve` (UX-08c): every address of the tree opens its page inside the layout, every old
 * address lands on its new one with its query and fragment, and the left bar holds Home, Research, Live, Schedules and Agents with
 * the section's views as tabs. The ids in the detail addresses need not exist: such a page says so itself, never the
 * catch-all "Page not found".
 */

const TREE = [
  "/",
  "/examples",
  "/examples/generate",
  "/research/summary",
  "/research/alphas",
  "/research/alphas/new",
  "/research/alphas/ema_cross",
  "/research/runs",
  "/research/runs/book",
  "/research/runs/compare",
  "/research/runs/r_1",
  "/research/optimize",
  "/research/optimize/job_1",
  "/research/strategies",
  "/research/strategies/new",
  "/research/strategies/crypto_core",
  "/research/datasets",
  "/research/datasets/download",
  "/research/datasets/lists/binance_spot",
  "/research/datasets/btc_1d",
  "/research/profiles",
  "/live",
  "/live/accounts",
  "/live/connectors",
  "/trading/orders",
  "/trading/positions",
  "/trading/logs",
  "/alerts",
  "/schedules",
  "/schedules/runs",
  "/agents",
  "/agents/ada",
  "/chat",
  "/plugins",
  "/plugins/acme/nothing",
  "/settings",
  "/tutorial",
  "/devices",
  "/setup",
];

// Every old address and where it is served now.
const OLD: [string, string][] = [
  ["/trading", "/live"],
  ["/trading?x=1#top", "/live?x=1#top"],
  ["/bots", "/agents"],
  ["/bots/ada?tab=skills", "/agents/ada?tab=skills"],
  ["/bots/schedules", "/schedules"],
  ["/bots/schedules/runs?state=failed", "/schedules/runs?state=failed"],
  ["/agents/schedules", "/schedules"],
  ["/agents/schedules?schedule=ada%3Amorning", "/schedules?schedule=ada%3Amorning"],
  ["/agents/schedules/runs?range=7d&bot=ada#top", "/schedules/runs?range=7d&bot=ada#top"],
  ["/research", "/research/summary"],
  ["/alphas", "/research/alphas"],
  ["/alphas/new", "/research/alphas/new"],
  ["/alphas?alpha=ema_cross", "/research/alphas/ema_cross"],
  ["/alphas/ema_cross?panel=code", "/research/alphas/ema_cross?tab=code"],
  ["/alphas/ema_cross?panel=results", "/research/alphas/ema_cross?tab=results"],
  ["/runs", "/research/runs"],
  ["/runs/book", "/research/runs/book"],
  ["/runs/r_1", "/research/runs/r_1"],
  ["/optimize", "/research/optimize"],
  ["/optimize/job_1", "/research/optimize/job_1"],
  ["/strategies", "/research/strategies"],
  ["/strategies/new", "/research/strategies/new"],
  ["/strategies/crypto_core", "/research/strategies/crypto_core"],
  ["/datasets", "/research/datasets"],
  ["/datasets/download", "/research/datasets/download"],
  ["/datasets/lists/binance_spot", "/research/datasets/lists/binance_spot"],
  ["/datasets/btc_1d?view=sql", "/research/datasets/btc_1d?view=sql"],
  ["/ohlcv", "/research/datasets?state=downloaded"],
  ["/profiles", "/research/profiles"],
  ["/connectors", "/live/accounts"],
  ["/connections", "/live/connectors?view=export"],
  ["/connections?tab=acting", "/live/connectors?view=export&tab=acting"],
  ["/paper", "/research/runs?kind=paper"],
  ["/settings?section=data", "/research/datasets?panel=storage"],
  ["/research/boards/movers", "/plugins"],
  ["/live/boards/movers", "/plugins"],
  ["/plugins/js/nothing?view=x", "/plugins/equitysi/nothing?view=x"],
];

const sidebar = (page: Page) => page.getByRole("navigation", { name: "Main navigation" });
const here = (page: Page) => page.evaluate(() => location.pathname + location.search + location.hash);

async function expectAPage(page: Page) {
  await expect(sidebar(page)).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: /^(Page not found|Something went wrong)$/ })).toHaveCount(0);
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      sessionStorage.setItem("seeded", "1");
    }
  });
});

test("every address of the tree opens its page and keeps its address", async ({ page }) => {
  for (const address of TREE) {
    await test.step(address, async () => {
      await page.goto(address);
      await expectAPage(page);
      expect(new URL(page.url()).pathname, address).toBe(address);
    });
  }
});

test("every old address lands on its new one, with its query and fragment", async ({ page }) => {
  for (const [old, now] of OLD) {
    await test.step(`${old} -> ${now}`, async () => {
      await page.goto(old);
      await expect.poll(() => here(page), old).toBe(now);
      await expectAPage(page);
    });
  }
});

test("the pair page of a phone's link opens Devices", async ({ page }) => {
  await page.goto("/pair");
  await expect.poll(() => new URL(page.url()).pathname).toBe("/devices");
});

test("an address no route has shows Page not found inside the layout", async ({ page }) => {
  await page.goto("/research/nothing-here");
  await expect(page.getByRole("heading", { level: 1, name: "Page not found" })).toBeVisible();
  await expect(sidebar(page)).toBeVisible();
});

test("the left bar: Home, Research, Live, Schedules and Agents, the tabs of a section and the system menu at the foot", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  for (const entry of ["Home", "Research", "Live", "Schedules", "Agents"]) await expect(nav.getByRole("link", { name: entry, exact: true })).toBeVisible();
  // Agents opens the list of agents and folds it from its chevron (UX11-17): no All agents row.
  await expect(nav.getByRole("button", { name: "Collapse Agents", exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: "All agents", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^System/ })).toBeVisible();

  await nav.getByRole("link", { name: "Research", exact: true }).click();
  await expect(page).toHaveURL(/\/research\/summary$/);
  const tabs = page.getByRole("navigation", { name: "Research views" });
  for (const view of ["Summary", "Alphas", "Runs", "Optimize", "Strategies", "Datasets", "Profiles"]) {
    await expect(tabs.getByRole("link", { name: view, exact: true })).toBeVisible();
  }
  await tabs.getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page).toHaveURL(/\/research\/runs$/);
  await expect(tabs.getByRole("link", { name: "Runs", exact: true })).toHaveAttribute("aria-current", "page");

  await nav.getByRole("link", { name: "Live", exact: true }).click();
  await expect(page).toHaveURL(/\/live$/);
  const live = page.getByRole("navigation", { name: "Live views" });
  for (const view of ["Summary", "Accounts", "Connectors", "Orders", "Positions", "Logs"]) {
    await expect(live.getByRole("link", { name: view, exact: true })).toBeVisible();
  }
  // The Alerts tab carries its unread count in its name.
  await expect(live.getByRole("link", { name: /^Alerts\b/ })).toBeVisible();

  await nav.getByRole("link", { name: "Schedules", exact: true }).click();
  await expect(page).toHaveURL(/\/schedules$/);
  const schedules = page.getByRole("navigation", { name: "Schedules views" });
  await expect(schedules.getByRole("link", { name: "Schedules", exact: true })).toHaveAttribute("aria-current", "page");
  await schedules.getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page).toHaveURL(/\/schedules\/runs$/);
  await expect(nav.getByRole("link", { name: "Schedules", exact: true })).toHaveAttribute("aria-current", "true");
});
