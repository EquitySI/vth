import { expect, test, type Locator, type Page } from "@playwright/test";

import { cli } from "./cli";

/**
 * The workspace shell against a real server (Spec 16 sections 13.1, 18.1 and 20, as UX11-17 changed it): a left bar of Home, Research,
 * Live, Schedules and Agents (the list of agents), the System menu, the top bar, the Command palette, the tabs of a section under its
 * page's title and one address per view. Screenshots go to `test-results/workspace/`.
 */

const SHOTS = "test-results/workspace";

const sidebar = (page: Page) => page.getByRole("navigation", { name: /Main navigation|Điều hướng chính/ });
const systemMenu = (page: Page) => page.getByRole("button", { name: /^(System|Hệ thống)/ });

async function pick(page: Page, group: RegExp, item: string) {
  const trigger = systemMenu(page);
  if ((await trigger.getAttribute("aria-expanded")) !== "true") await trigger.click();
  await page.getByRole("group", { name: group }).getByRole("menuitemcheckbox", { name: item }).click();
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      sessionStorage.setItem("seeded", "1");
    }
  });
});

test("Home, Research, Live, Schedules and Agents, Agents open, and the shell's top bar without a status bar or bottom panel", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  for (const entry of ["Home", "Research", "Live", "Schedules", "Agents"]) await expect(nav.getByRole("link", { name: entry, exact: true })).toBeVisible();
  await expect(nav.getByRole("button", { name: "Collapse Agents", exact: true })).toHaveAttribute("aria-expanded", "true");
  for (const button of ["Search agents", "Filter agents"]) await expect(nav.getByRole("button", { name: button, exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: "New agent", exact: true })).toHaveAttribute("href", "/agents?new=1");
  await expect(nav.getByRole("link", { name: "All agents", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Copy address", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Agent Dock/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Bot Dock/ })).toHaveCount(0);
  await expect(page.locator("footer")).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Language" })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/shell-light.png` });
});

test("navigation by address: a view opens at its address, a reload keeps it, back and forward follow", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  const tabs = page.getByRole("navigation", { name: "Research views" });
  await nav.getByRole("link", { name: "Research", exact: true }).click();
  await tabs.getByRole("link", { name: "Alphas", exact: true }).click();
  await expect(page).toHaveURL(/\/research\/alphas$/);
  await page.reload();
  await expect(page).toHaveURL(/\/research\/alphas$/);
  await expect(nav.getByRole("link", { name: "Research", exact: true })).toHaveAttribute("aria-current", "true");
  await expect(tabs.getByRole("link", { name: "Alphas", exact: true })).toHaveAttribute("aria-current", "page");

  await tabs.getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page).toHaveURL(/\/research\/runs$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/research\/alphas$/);
  await expect(tabs.getByRole("link", { name: "Alphas", exact: true })).toHaveAttribute("aria-current", "page");
  await page.goForward();
  await expect(page).toHaveURL(/\/research\/runs$/);
});

test("the tabs of a section are under the page's title, and Research's period stays across its tabs", async ({ page }) => {
  await page.goto("/research/runs?period=30d");
  const title = page.getByRole("heading", { level: 1, name: "Runs", exact: true });
  const tabs = page.getByRole("navigation", { name: "Research views" });
  await expect(title).toBeVisible();
  await expect(tabs).toBeVisible();
  const [top, row] = [await title.boundingBox(), await tabs.boundingBox()];
  expect((top?.y ?? 0) < (row?.y ?? 0)).toBe(true);
  // The one period picker is the shell's, at the end of the page's actions.
  await expect(page.getByRole("button", { name: /change the period/ })).toHaveCount(1);
  await expect(page.getByRole("button", { name: /Last 30 days/ })).toBeVisible();
  await tabs.getByRole("link", { name: "Strategies", exact: true }).click();
  await expect(page).toHaveURL(/\/research\/strategies\?period=30d$/);
  await tabs.getByRole("link", { name: "Datasets", exact: true }).click();
  await expect(page).toHaveURL(/\/research\/datasets$/);
  await expect(page.getByRole("button", { name: /change the period/ })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/section-header.png` });
});

test("the Agents list's open or closed state, sort and filters survive a reload", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  await nav.getByRole("button", { name: "Filter agents", exact: true }).click();
  await page.getByRole("menuitemcheckbox", { name: "Name", exact: true }).click();
  await nav.getByRole("button", { name: "Collapse Agents", exact: true }).click();
  await expect(nav.getByRole("button", { name: "Expand Agents", exact: true })).toHaveAttribute("aria-expanded", "false");
  await page.reload();
  await expect(nav.getByRole("button", { name: "Expand Agents", exact: true })).toHaveAttribute("aria-expanded", "false");
  await nav.getByRole("button", { name: "Expand Agents", exact: true }).click();
  await nav.getByRole("button", { name: "Filter agents", exact: true }).click();
  await expect(page.getByRole("menuitemcheckbox", { name: "Name", exact: true })).toHaveAttribute("aria-checked", "true");
});

test("the System menu has the Plugin manager", async ({ page }) => {
  await page.goto("/");
  await systemMenu(page).click();
  await page.getByRole("menuitem", { name: /^Plugin manager/ }).click();
  await expect(page).toHaveURL(/\/plugins$/);
});

test("the language is chosen in the System menu and kept", async ({ page }) => {
  await page.goto("/");
  await systemMenu(page).click();
  await expect(page.getByText("Design review aid")).toHaveCount(0);
  await pick(page, /^Language$/, "Tiếng Việt");
  await expect(sidebar(page).getByRole("link", { name: "Trang chủ", exact: true })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "vi");
  await page.screenshot({ path: `${SHOTS}/shell-vi.png` });
  await page.reload();
  await expect(sidebar(page).getByRole("link", { name: "Trang chủ", exact: true })).toBeVisible();
  await pick(page, /^Ngôn ngữ$/, "English");
  await expect(sidebar(page).getByRole("link", { name: "Home", exact: true })).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
});

test("both themes: the System menu changes the colours and the choice is kept", async ({ page }) => {
  await page.goto("/");
  const colour = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await pick(page, /^Theme$/, "Light");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  const light = await colour();
  await page.screenshot({ path: `${SHOTS}/shell-theme-light.png` });
  await pick(page, /^Theme$/, "Dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  const dark = await colour();
  expect(dark).not.toBe(light);
  await page.screenshot({ path: `${SHOTS}/shell-theme-dark.png` });
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  expect(await colour()).toBe(dark);
});

test("Ctrl+J opens the jobs list and Escape closes it", async ({ page }) => {
  await page.goto("/");
  await expect(sidebar(page)).toBeVisible();
  await page.keyboard.press("Control+j");
  const list = page.getByRole("dialog", { name: /jobs/i });
  await expect(list).toBeVisible();
  await page.screenshot({ path: `${SHOTS}/jobs-list.png` });
  await page.keyboard.press("Escape");
  await expect(list).toHaveCount(0);
});

test("Ctrl+K finds a view and opens it at its address, and the System menu has the palette", async ({ page }) => {
  await page.goto("/");
  await expect(sidebar(page)).toBeVisible();
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "Command palette" });
  await expect(palette).toBeVisible();
  await palette.getByRole("combobox").fill("runs");
  await page.screenshot({ path: `${SHOTS}/palette.png` });
  await palette.getByRole("option", { name: /Runs/ }).first().click();
  await expect(page).toHaveURL(/\/runs$/);
  await expect(palette).toHaveCount(0);

  await systemMenu(page).click();
  await page.getByRole("menuitem", { name: /^Command palette/ }).click();
  await expect(page.getByRole("dialog", { name: "Command palette" })).toBeVisible();
});

test("the bots of the PC are rows of the sidebar and a press on one opens its page and the dock", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  const row = nav.getByRole("link", { name: /analyst/i }).first();
  await expect(row).toBeVisible();
  await row.click();
  await expect(page).toHaveURL(/\/agents\/analyst-e2e$/);
});

test("a row of an agent has the mark of the agent's page, and a new one at the bar's next refresh", async ({ page, request }) => {
  /** The colour and the drawing of the mark in `place`, whatever its size. */
  const mark = (place: Locator) => place.locator("span[data-tint]").first().evaluate((one) => `${one.getAttribute("data-tint")} ${one.querySelector("svg")?.innerHTML ?? "no drawing"}`);
  const set = async (style: string, tint: string) => expect((await cli(request, ["bots", "avatar", "--style", style, "--tint", tint, "--", "analyst-e2e"])).ok()).toBe(true);
  await set("5", "2");
  await page.goto("/agents/analyst-e2e");
  const row = sidebar(page).locator("a[data-agent]").filter({ hasText: /analyst/i }).first();
  const button = page.getByRole("button", { name: /^Change the avatar of / }).first();
  await expect(button).toBeVisible();
  await expect.poll(() => mark(row)).toMatch(/^2 /);
  const first = await mark(row);
  expect(first).not.toContain("no drawing");
  expect(await mark(button)).toBe(first);
  await page.screenshot({ path: `${SHOTS}/left-bar-marks.png` });

  await set("3", "4");
  await page.reload();
  await expect.poll(() => mark(row)).toMatch(/^4 /);
  await expect.poll(() => mark(button)).toBe(await mark(row));
  expect(await mark(row)).not.toBe(first);
});
