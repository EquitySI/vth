import { expect, test, type Page } from "@playwright/test";
import { cli } from "./cli";

/**
 * The layout audit of the PC screens (UX11-10, design PR 51 and PR 54) on a real `vth serve`: at 1024 px, the narrowest
 * PC window, no page of the route list scrolls sideways; Runs and Datasets scroll with the page, never inside a box of
 * their own. The ids in the detail addresses need not exist: such a page says so itself.
 */

// The route list of url-tree.spec.ts.
const ROUTES = [
  "/",
  "/examples",
  "/research/summary",
  "/research/alphas",
  "/research/alphas/new",
  "/research/alphas/ema_cross",
  "/research/runs",
  "/research/runs/book",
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
  "/agents",
  "/agents/schedules",
  "/agents/schedules/runs",
  "/agents/ada",
  "/chat",
  "/plugins",
  "/plugins/acme/nothing",
  "/settings",
  "/tutorial",
  "/devices",
  "/setup",
];

const NARROWEST_PC = { width: 1024, height: 800 };

/** What scrolls sideways: the document, and the box the page scrolls in (the first scrolling box around `main`). */
function sideways(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const found: string[] = [];
    const root = document.documentElement;
    if (root.scrollWidth > root.clientWidth + 1) found.push(`the document is ${root.scrollWidth} px in a ${root.clientWidth} px window`);
    let box = document.querySelector("main")?.parentElement ?? null;
    while (box !== null && !/(auto|scroll)/.test(getComputedStyle(box).overflowY)) box = box.parentElement;
    if (box !== null && box.scrollWidth > box.clientWidth + 1) found.push(`the page is ${box.scrollWidth} px in a ${box.clientWidth} px view`);
    return found;
  });
}

/** Every box inside the page that scrolls up and down on its own. */
function innerScrolls(page: Page): Promise<string[]> {
  return page.evaluate(() =>
    [...document.querySelectorAll("main *")]
      .filter((element) => /(auto|scroll)/.test(getComputedStyle(element).overflowY) && element.scrollHeight > element.clientHeight + 1)
      .map((element) => `${element.tagName.toLowerCase()} "${element.getAttribute("aria-label") ?? element.className}" ${element.scrollHeight} px in ${element.clientHeight} px`),
  );
}

async function openPage(page: Page, address: string) {
  await page.goto(address);
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
}

// The Agent Dock is closed: the page has the whole 1024 px beside the left bar. (Opened, the dock leaves the page 408 px,
// under the 640 px a page keeps beside it; that is the shell's to settle, not the primitives'.)
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      localStorage.setItem("vt-dock", JSON.stringify({ open: false }));
      sessionStorage.setItem("seeded", "1");
    }
  });
});

test("no page of the route list scrolls sideways at 1024 px", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize(NARROWEST_PC);
  for (const address of ROUTES) {
    await test.step(address, async () => {
      await openPage(page, address);
      await expect.poll(() => sideways(page), address).toEqual([]);
      // Once more after the data had time to arrive: a late row must not widen the page either.
      await page.waitForTimeout(500);
      expect(await sideways(page), address).toEqual([]);
    });
  }
});

test.describe("Runs and Datasets scroll with the page", () => {
  test.beforeAll(async ({ request }) => {
    await cli(request, ["data", "sample"]);
    for (const lookback of [10, 15]) {
      const out = await (await cli(request, ["backtest", "-a", "sample_momentum", "-d", "sample_panel", "-P", `lookback=${lookback}`])).json();
      expect(out.ok, JSON.stringify(out.error)).toBe(true);
    }
  });

  for (const size of [NARROWEST_PC, { width: 1440, height: 900 }]) {
    test(`at ${size.width} px no box inside Runs or Datasets scrolls on its own`, async ({ page }) => {
      await page.setViewportSize(size);
      await openPage(page, "/research/runs");
      await expect(page.getByRole("table", { name: "Runs" }).getByRole("row").nth(3)).toBeVisible();
      await expect.poll(() => innerScrolls(page)).toEqual([]);

      await openPage(page, "/research/datasets");
      await expect(page.getByText("sample_panel").first()).toBeVisible();
      await expect.poll(() => innerScrolls(page)).toEqual([]);
      expect(await sideways(page)).toEqual([]);
    });
  }
});

test.describe("the top bar and the dock edge", () => {
  test("every control at the top bar's end is one 28 px chip (SH-03)", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 900 });
    await openPage(page, "/");
    const heights = await page.evaluate(() =>
      [...document.querySelectorAll("header > div:last-child > :is(button, a[href])")].map((element) => `${element.getAttribute("aria-label") ?? element.textContent}: ${Math.round(element.getBoundingClientRect().height)}`),
    );
    expect(heights.length).toBeGreaterThan(1);
    for (const height of heights) expect(height).toMatch(/: 28$/);
  });

  test("the dock's edge shows the focus ring when the keyboard is on it (SH-21)", async ({ page }) => {
    await page.setViewportSize({ width: 1400, height: 900 });
    await openPage(page, "/");
    await page.getByRole("button", { name: "Agent Dock" }).click();
    const edge = page.getByRole("separator", { name: "Chat panel width" });
    await expect(edge).toBeVisible();
    await edge.focus();
    await page.keyboard.press("ArrowLeft");
    await expect(edge).toBeFocused();
    const outline = await edge.evaluate((element) => getComputedStyle(element).outlineStyle);
    expect(outline).not.toBe("none");
  });
});
