import { expect, test } from "@playwright/test";
import { cli } from "./cli";

test.beforeAll(async ({ request }) => {
  await cli(request, ["bots", "delete", "scout", "--purge"]).catch(() => undefined);
  await cli(request, ["departments", "delete", "research", "--force"]).catch(() => undefined);
});

test.afterAll(async ({ request }) => {
  await cli(request, ["bots", "delete", "scout", "--purge"]).catch(() => undefined);
  await cli(request, ["departments", "delete", "research", "--force"]).catch(() => undefined);
});

test("bots: create department and bot, edit AGENT.md, add memory note, see in org view, delete bot", async ({
  page,
}) => {
  await page.goto("/bots");
  await expect(page.getByRole("heading", { name: "Bots" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Chief of staff" })).toBeVisible();

  // Create department "research"
  await page.getByRole("button", { name: "New department" }).click();
  const deptDialog = page.getByRole("dialog");
  await expect(deptDialog).toBeVisible();
  await deptDialog.getByPlaceholder("e.g. ops").fill("research");
  await deptDialog.getByRole("button", { name: "Create" }).click();
  await expect(deptDialog).toHaveCount(0);

  // Create bot "scout" in department "research"
  await page.getByRole("button", { name: "New bot", exact: true }).click();
  const botDialog = page.getByRole("dialog");
  await expect(botDialog).toBeVisible();
  await botDialog.getByPlaceholder("e.g. Analyst 2").fill("Scout");
  await botDialog.locator("select").first().selectOption("research");
  await botDialog.getByRole("button", { name: "Create bot" }).click();
  await expect(botDialog).toHaveCount(0);

  // Both the department and the bot are now visible in the org grid
  await expect(page.getByRole("heading", { name: "Research" })).toBeVisible();
  await expect(page.locator('[data-testid="bot-row-scout"]')).toBeVisible();
  await expect(page.locator('[data-testid="bot-row-scout"]').getByText("Scout", { exact: true })).toBeVisible();

  // Open bot workspace
  await page.locator('[data-testid="bot-row-scout"]').click();
  await expect(page).toHaveURL(/\/bots\/scout/);
  await expect(page.getByRole("heading", { name: "Scout" })).toBeVisible();

  // Edit AGENT.md
  await page.getByRole("tab", { name: "Instructions" }).click();
  const textarea = page.getByLabel("AGENT.md instructions");
  await expect(textarea).toBeVisible();
  await textarea.fill("# Scout\n\nCustom instructions for scout.\n");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved")).toBeVisible();

  // Add a memory note
  await page.getByRole("tab", { name: "Memory" }).click();
  const noteInput = page.getByPlaceholder("Add a note...");
  await expect(noteInput).toBeVisible();
  await noteInput.fill("Discovered new momentum signal");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByLabel("memory/MEMORY.md editor")).toHaveValue(
    /Discovered new momentum signal/
  );

  // See them in org view
  await page.getByRole("main").getByRole("link", { name: "Bots" }).click();
  await expect(page).toHaveURL("/bots");
  await expect(page.getByRole("heading", { name: "Research" })).toBeVisible();
  await expect(page.locator('[data-testid="bot-row-scout"]')).toBeVisible();

  // Delete the bot
  await page.getByRole("button", { name: "Actions for Scout" }).click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  const deleteDialog = page.getByRole("dialog");
  await expect(deleteDialog).toBeVisible();
  await deleteDialog.getByRole("button", { name: "Delete bot" }).click();
  await expect(deleteDialog).toHaveCount(0);
  await expect(page.locator('[data-testid="bot-row-scout"]')).toHaveCount(0);
});
