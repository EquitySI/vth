import { expect, test, type Page } from "@playwright/test";

// Plugins is a PC feature (COM-10): a phone and a tablet have no Plugins item in the sidebar, the System menu or the
// Command palette, and a link to `/plugins` or `/plugins/js/<name>` opens Home. A touch-only device (a coarse pointer,
// no fine one, nothing that hovers) is a phone or a tablet at any width, an iPad at 1 024 px too (PLG-46). At 1280 px,
// and at 1 024 px with a mouse, both are there (the plugin pages themselves are in system-pages.spec.ts and
// plugins-js.spec.ts). Below 1 024 px the web is the app (SH-13): Chat, Agents and Settings, with no menu, every other
// address landing on Chat.

const sidebar = (page: Page) => page.getByRole("navigation", { name: "Main navigation" });
const systemMenu = (page: Page) => page.getByRole("button", { name: /^System/ });

async function openSidebar(page: Page) {
  if (!(await sidebar(page).isVisible())) await page.keyboard.press("Control+b");
  await expect(sidebar(page)).toBeVisible();
}

for (const [device, width, height, touch] of [
  ["phone", 390, 844, false],
  ["tablet", 820, 1180, false],
  ["touch phone", 390, 844, true],
  ["touch tablet", 820, 1180, true],
  ["touch tablet", 1024, 1366, true],
  ["touch tablet in landscape", 1366, 1024, true],
] as const) {
  test.describe(`${device} (${width} px)`, () => {
    test.use({ viewport: { width, height }, hasTouch: touch });

    test("is the device it says", async ({ page }) => {
      await page.goto("/");
      expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches && !matchMedia("(any-pointer: fine)").matches)).toBe(touch);
    });

    const app = width < 1024;

    test("the sidebar, the System menu and the Command palette have no Plugins entry", async ({ page }) => {
      if (app) {
        await page.goto("/");
        await expect(page).toHaveURL(/\/chat$/);
        await expect(sidebar(page).getByRole("button", { name: "Agents" })).toBeVisible();
        await expect(page.getByRole("link", { name: /Plugins/ })).toHaveCount(0);
        // More of a phone and Arrange of a tablet list every place, and Settings every page of its own: neither has Plugins.
        await sidebar(page).getByRole("button", { name: width < 700 ? "More" : "Arrange" }).click();
        const sheet = page.getByRole("dialog", { name: width < 700 ? "More" : "Arrange" });
        await expect(sheet.getByRole("button", { name: "Settings", exact: true })).toBeVisible();
        await expect(page.getByText(/Plugin/)).toHaveCount(0);
        await sheet.getByRole("button", { name: "Settings", exact: true }).click();
        await expect(page.getByRole("button", { name: /^Appearance/ })).toBeVisible();
        await expect(page.getByText(/Plugin/)).toHaveCount(0);
        await page.keyboard.press("Control+k");
        await expect(page.getByRole("dialog", { name: "Command palette" })).toHaveCount(0);
        return;
      }
      await page.goto("/");
      await openSidebar(page);
      await expect(sidebar(page).getByRole("link", { name: "Schedules", exact: true })).toBeVisible();
      await expect(page.getByRole("link", { name: /Plugins/ })).toHaveCount(0);
      await expect(page.getByRole("group", { name: "Plugins" })).toHaveCount(0);

      await systemMenu(page).click();
      await expect(page.getByRole("menuitem", { name: "Settings" })).toBeVisible();
      await expect(page.getByRole("menuitem", { name: /^Plugin/ })).toHaveCount(0);
      await page.keyboard.press("Escape");

      await page.keyboard.press("Control+k");
      const palette = page.getByRole("dialog", { name: "Command palette" });
      await expect(palette).toBeVisible();
      await palette.getByRole("combobox").fill("plugins");
      await expect(palette.getByRole("option", { name: /Plugins/ })).toHaveCount(0);
      await palette.getByRole("combobox").fill("settings");
      await expect(palette.getByRole("option", { name: /Settings/ }).first()).toBeVisible();
    });

    for (const address of ["/plugins", "/plugins?tab=js", "/plugins/marketplace", "/plugins/js/yahoo-chart"]) {
      test(`${address} opens ${app ? "Chat" : "Home"}, with no plugin page and no plugin list read`, async ({ page }) => {
        const reads: string[] = [];
        page.on("request", (request) => {
          // The page itself is a navigation to /plugins; what must not follow it is a read of the plugin list or its files.
          if (request.resourceType() !== "document" && /plugins/.test(new URL(request.url()).pathname)) reads.push(request.url());
        });
        await page.goto(address);
        await expect(page).toHaveURL(app ? /\/chat$/ : /\/$/);
        await expect(page.locator(app ? "[data-platform='app']" : "main[data-platform]").first()).toBeVisible();
        await expect(page.getByRole("heading", { name: /Plugins|JS plugins/ })).toHaveCount(0);
        await expect(page.locator("iframe")).toHaveCount(0);
        expect(reads, reads.join(", ")).toEqual([]);
      });
    }
  });
}

test.describe("PC with a mouse (1024 px)", () => {
  test.use({ viewport: { width: 1024, height: 768 }, hasTouch: false });

  test("keeps the Plugin manager and the page", async ({ page }) => {
    await page.goto("/");
    // The left bar lists the installed JS plugins only (none here); the Plugin manager is in the System menu (UX11-17).
    await systemMenu(page).click();
    await expect(page.getByRole("menuitem", { name: "Plugin manager" })).toBeVisible();
    await page.keyboard.press("Escape");
    await page.goto("/plugins");
    await expect(page).toHaveURL(/\/plugins$/);
    await expect(page.getByRole("heading", { level: 1, name: "Plugins" })).toBeVisible();
  });
});

test.describe("PC (1280 px)", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("the System menu and the Command palette still have Plugins, and /plugins opens it", async ({ page }) => {
    await page.goto("/");
    await expect(sidebar(page)).toBeVisible();
    await systemMenu(page).click();
    await expect(page.getByRole("menuitem", { name: "Plugin manager" })).toBeVisible();
    await page.keyboard.press("Escape");
    await page.keyboard.press("Control+k");
    const palette = page.getByRole("dialog", { name: "Command palette" });
    await palette.getByRole("combobox").fill("plugins");
    await expect(palette.getByRole("option", { name: /Plugins/ }).first()).toBeVisible();
    await page.keyboard.press("Escape");
    await page.goto("/plugins");
    await expect(page).toHaveURL(/\/plugins$/);
    await expect(page.getByRole("heading", { level: 1, name: "Plugins" })).toBeVisible();
  });
});
