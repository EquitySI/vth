import { expect, test, type APIRequestContext } from "@playwright/test";
import { cli } from "./cli";

// The Bots page and the bot workspace (Spec 16 sections 18.21 and 18.22, Spec 39 section 8): New bot asks no id, the
// workspace edits the profile and a memory file, and `bots profile show` finds the change.

const DEPARTMENT = "e2e-lab";
const DEPARTMENT_NAME = "E2E Lab";
// The id the command makes from the name `Scout E2E` (D-130): nothing in the page asks for it.
const BOT = "scout-e2e";

interface Profile {
  files: Record<"AGENTS.md" | "SOUL.md" | "MEMORY.md", { text: string }>;
}

async function data<T>(request: APIRequestContext, argv: string[]): Promise<T> {
  const body = await (await cli(request, argv)).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

async function clean(request: APIRequestContext) {
  await cli(request, ["bots", "delete", "--purge", "--", BOT]).catch(() => undefined);
  await cli(request, ["departments", "delete", "--force", "--", DEPARTMENT]).catch(() => undefined);
}

test.beforeEach(async ({ request }) => {
  await clean(request);
  await data(request, ["departments", "create", "--name", DEPARTMENT_NAME, "--", DEPARTMENT]);
});

test.afterEach(async ({ request }) => {
  await clean(request);
});

test("bots: New bot asks no id, the workspace edits the profile and a memory file, and the list shows it by department", async ({ page, request }) => {
  await page.goto("/bots");
  await expect(page.getByRole("heading", { name: "Bots", level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Chief of staff", level: 2 })).toBeVisible();

  // New bot: a name and what it does; the department is under More, and there is no id field.
  await page.getByRole("button", { name: "New bot", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "New bot" });
  await dialog.getByLabel("Name").fill("Scout E2E");
  await expect(dialog.getByLabel(/\bid\b/i)).toHaveCount(0);
  await dialog.getByRole("button", { name: "More", exact: true }).click();
  await dialog.getByRole("combobox", { name: "Department" }).click();
  await page.getByRole("option", { name: DEPARTMENT_NAME }).click();
  await dialog.getByRole("button", { name: "Create bot" }).click();

  // The page of the new bot opens by the id the command made from the name.
  await expect(page).toHaveURL(new RegExp(`/bots/${BOT}$`));
  await expect(page.getByRole("heading", { name: "Scout E2E", level: 1 })).toBeVisible();
  const made = await data<{ name: string; department: string | null }>(request, ["bots", "show", "--", BOT]);
  expect(made).toMatchObject({ name: "Scout E2E", department: DEPARTMENT });

  // Settings: the profile and the memory index, each written with its own command.
  const settings = page.getByRole("button", { name: "Settings", exact: true });
  await expect(settings).toBeEnabled();
  await settings.click();
  // The dock's dialog: one Settings dialog for the page and the dock.
  const popup = page.getByRole("dialog");
  await expect(popup.getByRole("heading", { name: "Bot settings: Scout E2E" })).toBeVisible();
  await expect(popup.getByTestId("config-template")).toBeVisible();
  await popup.getByRole("tab", { name: "AGENTS.md" }).click();
  const agents = popup.getByRole("textbox", { name: "AGENTS.md" });
  await agents.fill(`${await agents.inputValue()}\nRule: answer in one paragraph.\n`);
  await popup.getByRole("tab", { name: "MEMORY.md" }).click();
  await popup.getByRole("textbox", { name: "MEMORY.md" }).fill("# Memory\n- 2026-12-08: the owner reads short answers\n");
  await popup.getByRole("button", { name: "Save", exact: true }).click();
  await expect(popup.getByRole("status")).toHaveText("Saved");
  await page.keyboard.press("Escape");
  await expect(popup).toHaveCount(0);

  const profile = await data<Profile>(request, ["bots", "profile", "show", "--", BOT]);
  expect(profile.files["AGENTS.md"].text).toContain("Rule: answer in one paragraph.");
  expect(profile.files["MEMORY.md"].text).toContain("the owner reads short answers");

  // The Profile and Memory tabs read the same text back, and the tab is in the address.
  await page.getByRole("tab", { name: "Profile" }).click();
  await expect(page).toHaveURL(/tab=profile/);
  await expect(page.getByText("Rule: answer in one paragraph.")).toBeVisible();
  await page.getByRole("tab", { name: /^Memory/ }).click();
  await expect(page).toHaveURL(/tab=memory/);
  await expect(page.getByText("the owner reads short answers")).toBeVisible();

  // An address of the old workspace lands on the view that took its place.
  await page.goto(`/bots/${BOT}?tab=instructions`);
  await expect(page).toHaveURL(new RegExp(`/bots/${BOT}\\?tab=profile$`));

  // Disable and Enable turn the bot off and on from its page.
  await page.getByRole("button", { name: "Disable Scout E2E" }).click();
  await expect(page.getByText("Scout E2E is off")).toBeVisible();
  expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", BOT])).enabled).toBe(false);
  await page.getByRole("button", { name: "Enable Scout E2E" }).click();
  await expect(page.getByText("Scout E2E is off")).toHaveCount(0);
  expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", BOT])).enabled).toBe(true);

  // The list shows the bot under its department, by name.
  await page.goto("/bots");
  await expect(page.getByRole("heading", { name: DEPARTMENT_NAME, level: 2 })).toBeVisible();
  const row = page.getByRole("list", { name: `${DEPARTMENT_NAME} bots` }).getByRole("button", { name: /Open Scout E2E/ });
  await expect(row).toBeVisible();
  await row.click();
  await expect(page).toHaveURL(new RegExp(`/bots/${BOT}$`));
});

test("bots: a disabled bot is muted in the list", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Scout E2E", "--department", DEPARTMENT]);
  await data(request, ["bots", "disable", "--", BOT]);
  await page.goto("/bots");
  const group = page.getByRole("list", { name: `${DEPARTMENT_NAME} bots` });
  const item = group.getByRole("listitem").filter({ hasText: "Scout E2E" });
  await expect(item.getByText("Cannot be chatted with")).toBeVisible();
  await expect(item.getByText("Off", { exact: true })).toBeVisible();
});

test("bots: Chat on a new bot opens that bot's own Home chat, never the chat of another bot", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Scout E2E", "--department", DEPARTMENT]);
  await page.goto(`/bots/${BOT}`);
  await expect(page.getByText("No chat yet. Its Home chat starts when you first talk to it.")).toBeVisible();

  await page.getByRole("button", { name: "Chat with Scout E2E" }).click();

  // The chat is the bot's Home, and its composer names the bot.
  await expect(page).toHaveURL(/\/chat\?session=/);
  await expect(page.getByRole("main").getByPlaceholder("Ask Scout E2E")).toBeVisible();
  const home = await data<{ session: { bot_id: string; home: boolean } }>(request, ["chat", "sessions", "home", "--bot", BOT]);
  expect(home.session).toMatchObject({ bot_id: BOT, home: true });
});

test("bots: /bots/<unknown> shows a not-found screen with a way back to the bots, not a failure to retry", async ({ page }) => {
  await page.goto("/bots/nope");
  await expect(page.getByRole("heading", { name: "This bot does not exist" })).toBeVisible();
  await expect(page.getByText("The bot did not load")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);

  await page.getByRole("button", { name: "Open Bots" }).click();
  await expect(page).toHaveURL(/\/bots$/);
  await expect(page.getByRole("heading", { name: "Bots", level: 1 })).toBeVisible();
});
