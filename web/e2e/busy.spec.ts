import { expect, test, type Page } from "@playwright/test";

/**
 * Busy and dialog behaviour (UX11-11, docs/loading.md) on a real `vth serve`: a press that reads an area again keeps its
 * control busy, the one live region says so, and after 2 s the control and the region say "Still working..."; both go with
 * the answer. A dialog keeps Tab inside, closes on a press on the dimmed page while nothing was typed, and says why it stays
 * open once something was.
 */

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.clear();
      localStorage.setItem("vt-dock", JSON.stringify({ open: false }));
      sessionStorage.setItem("seeded", "1");
    }
  });
});

/** From now on every command answers 4 s late, as a busy PC does; the answer itself is the server's. */
async function answerLate(page: Page): Promise<void> {
  await page.route("**/api/v1/cli", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 4_000));
    await route.continue();
  });
}

test("a refresh keeps its button busy, says Working… then Still working... at 2 s, and frees it with the answer", async ({ page }) => {
  await page.goto("/research/summary");
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
  const refresh = page.getByRole("button", { name: "Refresh" });
  await expect(refresh).toBeVisible();
  await expect(refresh).not.toHaveAttribute("aria-busy");

  await answerLate(page);
  const region = page.getByRole("status").filter({ hasText: /Working…|Still working\.\.\./ });
  await refresh.click();
  await expect(refresh).toHaveAttribute("aria-busy", "true");
  await expect(region).toContainText("Working…");
  await expect(refresh).not.toHaveAttribute("title");

  await expect(refresh).toHaveAttribute("title", "Still working...", { timeout: 3_500 });
  await expect(region).toContainText("Still working...");

  await expect(refresh).not.toHaveAttribute("aria-busy", { timeout: 15_000 });
  await expect(refresh).not.toHaveAttribute("title");
  await expect(region).toHaveCount(0);
});

test("a dialog keeps Tab inside, closes on a press outside, and stays open once something was typed", async ({ page }) => {
  // The form of one venue has its address (connectors.spec.ts).
  await page.goto("/live/connectors?add=fake");
  const dialog = page.getByRole("dialog", { name: "Add a connection to Fake connector" });
  await expect(dialog).toBeVisible();
  const inside = () => dialog.evaluate((box) => box.contains(document.activeElement));

  // Shift+Tab from the first control goes to the last, Tab from the last back to the first: the focus never leaves it.
  const close = dialog.getByRole("button", { name: "Close" });
  await close.focus();
  await page.keyboard.press("Shift+Tab");
  expect(await inside()).toBe(true);
  await expect(close).not.toBeFocused();
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  for (let step = 0; step < 20; step += 1) {
    await page.keyboard.press("Tab");
    expect(await inside()).toBe(true);
  }

  // A press on the dimmed page with nothing typed closes it.
  await page.mouse.click(4, 4);
  await expect(dialog).toHaveCount(0);

  // Once something was typed, a press outside keeps it and says why; Escape still closes it.
  await page.goto("/live/connectors?add=fake");
  await dialog.getByLabel("Account name").fill("e2e-busy");
  await page.mouse.click(4, 4);
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("status")).toHaveText("Your changes are not saved. Use Close or press Escape to discard them.");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
});
