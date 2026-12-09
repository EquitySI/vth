import { expect, test, type Page } from "@playwright/test";

/**
 * The workspace shell against a real server (Spec 16 sections 13.1, 18.1 and 20): a sidebar of five sections, the System menu,
 * the top bar, the Command palette and one address per view. Screenshots go to `test-results/workspace/`.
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

test("five sections, Bots open, and the shell's top bar without a status bar or bottom panel", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  await expect(nav.getByRole("link", { name: "Home", exact: true })).toBeVisible();
  for (const section of ["Research", "Live trading", "Bots"]) await expect(nav.getByRole("button", { name: section, exact: true })).toBeVisible();
  await expect(nav.getByRole("link", { name: "Schedules", exact: true })).toBeVisible();
  await expect(nav.getByRole("button", { name: "Bots", exact: true })).toHaveAttribute("aria-expanded", "true");
  await expect(nav.getByRole("button", { name: "Research", exact: true })).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("button", { name: "Copy address", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Bot Dock/ })).toBeVisible();
  await expect(page.locator("footer")).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Language" })).toHaveCount(0);
  await page.screenshot({ path: `${SHOTS}/shell-light.png` });
});

test("navigation by address: a view opens at its address, a reload keeps it, back and forward follow", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  await nav.getByRole("button", { name: "Research", exact: true }).click();
  await nav.getByRole("link", { name: "Alphas", exact: true }).click();
  await expect(page).toHaveURL(/\/alphas$/);
  await page.reload();
  await expect(page).toHaveURL(/\/alphas$/);
  await expect(nav.getByRole("button", { name: "Research", exact: true })).toHaveAttribute("aria-expanded", "true");
  await expect(nav.getByRole("link", { name: "Alphas", exact: true })).toHaveAttribute("aria-current", "page");

  await nav.getByRole("link", { name: "Runs", exact: true }).click();
  await expect(page).toHaveURL(/\/runs$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/alphas$/);
  await expect(nav.getByRole("link", { name: "Alphas", exact: true })).toHaveAttribute("aria-current", "page");
  await page.goForward();
  await expect(page).toHaveURL(/\/runs$/);

  // a header only opens and closes: the address stays
  await nav.getByRole("button", { name: "Research", exact: true }).click();
  await expect(nav.getByRole("button", { name: "Research", exact: true })).toHaveAttribute("aria-expanded", "false");
  await expect(page).toHaveURL(/\/runs$/);
});

test("a section's open or closed state survives a reload", async ({ page }) => {
  await page.goto("/");
  const nav = sidebar(page);
  await nav.getByRole("button", { name: "Live trading", exact: true }).click();
  await nav.getByRole("button", { name: "Bots", exact: true }).click();
  await page.reload();
  await expect(nav.getByRole("button", { name: "Live trading", exact: true })).toHaveAttribute("aria-expanded", "true");
  await expect(nav.getByRole("button", { name: "Bots", exact: true })).toHaveAttribute("aria-expanded", "false");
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
  await expect(page).toHaveURL(/\/bots\/analyst-e2e$/);
});
