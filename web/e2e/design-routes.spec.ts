import { expect, test, type Page } from "@playwright/test";

/**
 * Every address of the design's route table and every old address of its redirect table, opened on a real `vth serve`
 * (UX-08o). Each one shows a page inside the layout and never the catch-all "Page not found" or the crash screen
 * "Something went wrong". The detail addresses name what the e2e home holds (the sample dataset, the alpha
 * `sample_momentum`, the agent `analyst-e2e`) where it exists, else an id that does not, whose page says so itself.
 *
 * Where the web lands an old address somewhere else than the design does, `WEB_LANDS` keeps the web's address with the
 * reason, so a change of either side shows here.
 */

// The route table of the design, one address per route, its parameters filled in.
const ROUTES = [
  "/",
  "/agents",
  "/agents/analyst-e2e",
  "/agents/schedules",
  "/agents/schedules/runs",
  "/alerts",
  "/chat",
  "/devices",
  "/examples/generate",
  "/live",
  "/live/accounts",
  "/live/connectors",
  "/ohlcv",
  "/pair",
  "/paper",
  "/plugins",
  "/plugins/marketplace",
  "/plugins/acme/nothing",
  "/research/alphas",
  "/research/alphas/sample_momentum",
  "/research/alphas/new",
  "/research/datasets",
  "/research/datasets/download",
  "/research/datasets/sample_panel",
  "/research/datasets/lists/binance_spot",
  "/research/optimize",
  "/research/optimize/job_1",
  "/research/profiles",
  "/research/runs",
  "/research/runs/book",
  "/research/runs/compare",
  "/research/runs/r_1",
  "/research/strategies",
  "/research/strategies/crypto_core",
  "/research/strategies/new",
  "/research/summary",
  "/settings",
  "/setup",
  "/trading/logs",
  "/trading/orders",
  "/trading/positions",
  "/tutorial",
];

// The design routes that are old addresses of the web too, and the path each one is served at.
const ROUTE_LANDS: Record<string, string> = {
  // Compare is the dialog of Runs on the web: the address opens it there (`/research/runs?compare=...`).
  "/research/runs/compare": "/research/runs",
  "/ohlcv": "/research/datasets",
  "/pair": "/devices",
  "/paper": "/research/alphas",
};

// The redirect table of the design: every old address and where the design serves it.
const OLD: [string, string][] = [
  ["/alphas", "/research/alphas"],
  ["/alphas?q=momentum&sort=sharpe_ratio&page=2", "/research/alphas?q=momentum&sort=sharpe_ratio&page=2"],
  ["/alphas?view=pool&pool=a,b", "/research/alphas?view=pool&pool=a%2Cb"],
  ["/alphas?alpha=mom_demo", "/research/alphas/mom_demo"],
  ["/alphas?alpha=mom_demo&scenario=large", "/research/alphas/mom_demo?scenario=large"],
  ["/alphas/new", "/research/alphas/new"],
  ["/alphas/mom_demo", "/research/alphas/mom_demo"],
  ["/alphas/mom_demo?panel=result", "/research/alphas/mom_demo?tab=results"],
  ["/alphas/mom_demo?panel=request", "/research/alphas/mom_demo?tab=optimize"],
  ["/alphas/mom_demo?panel=optimize", "/research/alphas/mom_demo?tab=optimize"],
  ["/alphas/mom_demo?panel=problems", "/research/alphas/mom_demo?tab=code"],
  ["/alphas/mom_demo?panel=validate", "/research/alphas/mom_demo?tab=code"],
  ["/alphas/mom_demo?panel=output&scenario=slow", "/research/alphas/mom_demo?scenario=slow&tab=code"],
  ["/alphas/mom_demo?panel=data", "/research/alphas/mom_demo?tab=setup"],
  ["/alphas/mom_demo#notes", "/research/alphas/mom_demo#notes"],
  ["/strategies", "/research/strategies"],
  ["/strategies/new?step=results&fit=r_9c1e4a7b", "/research/strategies/new?step=results&fit=r_9c1e4a7b"],
  ["/strategies/crypto_core?view=runs", "/research/strategies/crypto_core?view=runs"],
  ["/runs", "/research/runs"],
  ["/runs?alpha=mom_demo&state=failed", "/research/runs?alpha=mom_demo&state=failed"],
  ["/runs/compare?ids=r_1,r_2", "/research/runs/compare?ids=r_1%2Cr_2"],
  ["/runs/book", "/research/runs/book"],
  ["/runs/r_67341871", "/research/runs/r_67341871"],
  ["/datasets", "/research/datasets"],
  ["/datasets/download?dataset=binance_ohlcv_1m", "/research/datasets/download?dataset=binance_ohlcv_1m"],
  ["/datasets/lists/binance", "/research/datasets/lists/binance"],
  ["/datasets/binance_ohlcv_1m?view=sql", "/research/datasets/binance_ohlcv_1m?view=sql"],
  ["/profiles", "/research/profiles"],
  ["/profiles?profile=vn_futures_vn30", "/research/profiles?profile=vn_futures_vn30"],
  ["/connectors", "/live/accounts"],
  ["/connectors?account=binance:main", "/live/accounts?account=binance%3Amain"],
  ["/connectors?account=binance:main&ticket=1", "/live/accounts?account=binance%3Amain&ticket=1"],
  ["/connections", "/live/connectors?view=export"],
  ["/connections?tab=acting", "/live/connectors?view=export&tab=acting"],
  ["/optimize", "/research/optimize"],
  ["/optimize?alpha=mom_demo", "/research/optimize?alpha=mom_demo"],
  ["/optimize/o_1", "/research/optimize/o_1"],
  ["/paper", "/research/alphas"],
  ["/paper?tab=history", "/research/alphas"],
  ["/trading", "/live"],
  ["/trading?scenario=trading", "/live?scenario=trading"],
  ["/bots", "/agents"],
  ["/bots/father", "/agents/father"],
  ["/bots/father?tab=sessions", "/agents/father?tab=sessions"],
  ["/schedules", "/agents/schedules"],
  ["/schedules?schedule=father%3Amorning-brief", "/agents/schedules?schedule=father%3Amorning-brief"],
  ["/research", "/research/summary"],
  ["/research?period=30d", "/research/summary?period=30d"],
  ["/settings?section=data", "/research/datasets?panel=storage"],
  ["/settings?scenario=data-error&section=data", "/research/datasets?scenario=data-error&panel=storage"],
  ["/settings?section=theme", "/settings?tab=theme"],
  ["/settings?section=harnesses&harness=codex", "/settings?harness=codex&tab=harnesses"],
  ["/research/boards/usage_cost", "/plugins/equitysi/usage-cost"],
  ["/live/boards/market_board?sort=change", "/plugins/equitysi/market-board"],
  ["/live/boards/kimnt93.dnse_dashboard", "/plugins/kimnt93/dnse-dashboard"],
  ["/live/boards/unknown_board", "/plugins"],
  ["/plugins?tab=js", "/plugins"],
  ["/plugins?tab=js&show=yanked", "/plugins?show=yanked"],
  ["/plugins?tab=all", "/plugins"],
  ["/plugins?tab=python", "/plugins/marketplace"],
  ["/plugins?tab=profile", "/plugins/marketplace"],
  ["/plugins?tab=dataset&q=vn30", "/plugins/marketplace"],
  ["/plugins?item=kimnt93/dnse-data&tab=all", "/plugins?item=kimnt93%2Fdnse-data"],
];

// Where the web serves an old address the design serves elsewhere, and why (found by a run of this spec). None of
// them is an error: each one opens a page.
const KEPT = "the web keeps the query as it was written, where the design writes it again (%2C, %3A)";
const PANEL = "the alpha page reads ?panel= itself: it opens the Code tab at that panel of the Studio";
const ALPHA = "the alpha list reads ?alpha= itself, where the design opens the alpha's page";
const BOARD = "a board opens the Plugins page, where the design names the board's plugin";
const PLUGINS = "the web's Plugins page turns ?tab= into the marketplace and its kinds itself";
const WEB_LANDS: Record<string, [now: string, why: string]> = {
  "/alphas?view=pool&pool=a,b": ["/research/alphas?view=pool&pool=a,b", KEPT],
  "/alphas?alpha=mom_demo": ["/research/alphas?alpha=mom_demo", ALPHA],
  "/alphas?alpha=mom_demo&scenario=large": ["/research/alphas?alpha=mom_demo&scenario=large", ALPHA],
  "/alphas/mom_demo?panel=result": ["/research/alphas/mom_demo?panel=result", PANEL],
  "/alphas/mom_demo?panel=request": ["/research/alphas/mom_demo?panel=request", PANEL],
  "/alphas/mom_demo?panel=optimize": ["/research/alphas/mom_demo?panel=optimize", PANEL],
  "/alphas/mom_demo?panel=problems": ["/research/alphas/mom_demo?panel=problems", PANEL],
  "/alphas/mom_demo?panel=validate": ["/research/alphas/mom_demo?panel=validate", PANEL],
  "/alphas/mom_demo?panel=output&scenario=slow": ["/research/alphas/mom_demo?panel=output&scenario=slow", PANEL],
  "/alphas/mom_demo?panel=data": ["/research/alphas/mom_demo?panel=data", PANEL],
  "/runs/compare?ids=r_1,r_2": ["/research/runs?compare=r_1%2Cr_2", "Compare is the dialog of Runs on the web"],
  "/connectors?account=binance:main": ["/live/accounts?account=binance:main", KEPT],
  "/connectors?account=binance:main&ticket=1": ["/live/accounts?account=binance:main&ticket=1", KEPT],
  "/settings?scenario=data-error&section=data": ["/research/datasets?panel=storage", "the Storage panel drops the rest of the query"],
  "/research/boards/usage_cost": ["/plugins", BOARD],
  "/live/boards/market_board?sort=change": ["/plugins", BOARD],
  "/live/boards/kimnt93.dnse_dashboard": ["/plugins", BOARD],
  "/plugins?tab=all": ["/plugins/marketplace", PLUGINS],
  "/plugins?tab=python": ["/plugins/marketplace?kind=source,execution,connector", PLUGINS],
  "/plugins?tab=profile": ["/plugins/marketplace?kind=profile", PLUGINS],
  "/plugins?tab=dataset&q=vn30": ["/plugins/marketplace?q=vn30&kind=dataset", PLUGINS],
  "/plugins?item=kimnt93/dnse-data&tab=all": ["/plugins/marketplace?item=kimnt93/dnse-data", PLUGINS],
};

const sidebar = (page: Page) => page.getByRole("navigation", { name: "Main navigation" });
const here = (page: Page) => page.evaluate(() => location.pathname + location.search + location.hash);

async function expectAPage(page: Page, address: string) {
  // Soft: one run lists every address that fails, not only the first.
  await expect.soft(sidebar(page), address).toBeVisible();
  await expect.soft(page.getByRole("heading", { level: 1 }).first(), address).toBeVisible();
  await expect.soft(page.getByRole("heading", { level: 1, name: /^(Page not found|Something went wrong)$/ }), address).toHaveCount(0);
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      sessionStorage.setItem("seeded", "1");
    }
  });
});

test("every route of the design opens a page, none the error screen", async ({ page }) => {
  test.setTimeout(300_000);
  for (const address of ROUTES) {
    await test.step(address, async () => {
      await page.goto(address);
      await expectAPage(page, address);
      await expect.soft.poll(() => new URL(page.url()).pathname, address).toBe(ROUTE_LANDS[address] ?? address);
    });
  }
});

test("every old address of the design lands on a page, where the design sends it or WEB_LANDS says", async ({ page }) => {
  test.setTimeout(600_000);
  for (const [old, now] of OLD) {
    const web = WEB_LANDS[old]?.[0] ?? now;
    await test.step(`${old} -> ${web}`, async () => {
      await page.goto(old);
      await expect.soft.poll(() => here(page), old).toBe(web);
      await expectAPage(page, old);
    });
  }
});
