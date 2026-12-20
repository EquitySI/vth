import { existsSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The Agents page and the agent's page (Spec 16 sections 18.21 and 18.22, Spec 39 section 8, UX11-34): New agent asks no
// id, the agent's page edits the profile and a memory file, and `bots profile show` finds the change; the table's row menu
// deletes, and the grouped view makes, renames and removes a department.

const DEPARTMENT = "e2e-lab";
const DEPARTMENT_NAME = "E2E Lab";
// The id the command makes from the name `Scout E2E` (D-130): nothing in the page asks for it.
const BOT = "scout-e2e";
// The bot the delete tests make and remove, and the department they make from the page.
const GONE = "gone-e2e";
const NEW_DEPARTMENT = "ops-e2e";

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
  await cli(request, ["bots", "delete", "--purge", "--", GONE]).catch(() => undefined);
  await cli(request, ["departments", "delete", "--force", "--", NEW_DEPARTMENT]).catch(() => undefined);
  await cli(request, ["departments", "delete", "--force", "--", DEPARTMENT]).catch(() => undefined);
}

test.beforeEach(async ({ request }) => {
  await clean(request);
  await data(request, ["departments", "create", "--name", DEPARTMENT_NAME, "--", DEPARTMENT]);
});

test.afterEach(async ({ request }) => {
  await clean(request);
});

test("bots: New agent asks no id, the agent's page edits the profile and a memory file, and the list shows it by department", async ({ page, request }) => {
  await page.goto("/agents");
  await expect(page.getByRole("heading", { name: "Agents", level: 1 })).toBeVisible();
  await expect(page.getByRole("table", { name: "Agents" })).toBeVisible();

  // New agent, Blank: a name and what it does, and there is no id field.
  await page.getByRole("button", { name: "New agent", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "New agent" });
  await dialog.getByRole("radio", { name: "Blank" }).click();
  await dialog.getByRole("button", { name: "Continue" }).click();
  await dialog.getByRole("textbox", { name: "Name" }).fill("Scout E2E");
  await expect(dialog.getByLabel(/\bid\b/i)).toHaveCount(0);
  await dialog.getByRole("button", { name: "Create", exact: true }).click();

  // The page of the new agent opens by the id the command made from the name.
  await expect(page).toHaveURL(new RegExp(`/agents/${BOT}\\?created=1$`));
  await expect(page.getByRole("heading", { name: "Scout E2E", level: 1 })).toBeVisible();
  const made = await data<{ name: string; department: string | null }>(request, ["bots", "show", "--", BOT]);
  expect(made).toMatchObject({ name: "Scout E2E" });
  await data(request, ["bots", "move", "--department", DEPARTMENT, "--", BOT]);

  // Settings, Profile, Edit: the profile and the memory index, each written with its own command.
  await page.getByRole("tab", { name: "Settings", exact: true }).click();
  await page.getByRole("radio", { name: "Profile" }).click();
  await page.getByRole("button", { name: /^Edit/ }).first().click();
  // The dock's dialog: one Settings dialog for the page and the dock.
  const popup = page.getByRole("dialog");
  await expect(popup.getByRole("heading", { name: "Bot settings: Scout E2E" })).toBeVisible();
  await popup.getByRole("tab", { name: "General" }).click();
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

  // Settings' Profile and Memory parts read the same text back, and the part is in the address.
  await page.getByRole("tab", { name: "Settings", exact: true }).click();
  await page.getByRole("radio", { name: "Profile" }).click();
  await expect(page).toHaveURL(/tab=profile/);
  await expect(page.getByText("Rule: answer in one paragraph.")).toBeVisible();
  await page.getByRole("radio", { name: "Memory" }).click();
  await expect(page).toHaveURL(/tab=memory/);
  await expect(page.getByText("the owner reads short answers")).toBeVisible();

  // An address of the old workspace lands on the view that took its place.
  await page.goto(`/agents/${BOT}?tab=instructions`);
  await expect(page).toHaveURL(new RegExp(`/agents/${BOT}\\?tab=profile$`));

  // "..." Turn off, and the notice's Turn on, turn the agent off and on from its page.
  await page.getByRole("button", { name: "More" }).click();
  await page.getByRole("menuitem", { name: /Turn off/ }).click();
  await expect(page.getByText("Scout E2E is off")).toBeVisible();
  expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", BOT])).enabled).toBe(false);
  await page.getByRole("button", { name: "Turn on", exact: true }).click();
  await expect(page.getByText("Scout E2E is off")).toHaveCount(0);
  expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", BOT])).enabled).toBe(true);

  // The grouped table shows the agent under its department, by name.
  await page.goto("/agents");
  await grouped(page);
  await expect(page.getByRole("heading", { name: DEPARTMENT_NAME, level: 2 })).toBeVisible();
  const row = page.getByRole("table", { name: `Agents of ${DEPARTMENT_NAME}` }).getByRole("button", { name: "Open Scout E2E" });
  await expect(row).toBeVisible();
  await row.click();
  await expect(page).toHaveURL(new RegExp(`/agents/${BOT}$`));
});

test("bots: a turned-off agent says Off in the table, and Turn on from its row menu turns it on", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Scout E2E", "--department", DEPARTMENT]);
  await data(request, ["bots", "disable", "--", BOT]);
  await page.goto("/agents");
  const row = page.getByRole("row").filter({ has: page.getByRole("button", { name: "Open Scout E2E" }) });
  await expect(row.getByText("Off", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: `Actions of ${BOT}` }).click();
  await page.getByRole("menuitem", { name: /Turn on/ }).click();
  await expect(row.getByText("Idle", { exact: true })).toBeVisible();
  expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", BOT])).enabled).toBe(true);
});

test("bots: Chat on a new bot opens that bot's own Home chat, never the chat of another bot", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Scout E2E", "--department", DEPARTMENT]);
  await page.goto(`/agents/${BOT}`);
  await expect(page.getByText("No session yet. Its Home session starts when you first talk to it.")).toBeVisible();

  await page.getByRole("button", { name: "Chat with Scout E2E" }).click();

  // The chat is the bot's Home, and its composer names the bot.
  await expect(page).toHaveURL(/\/chat\?session=/);
  await expect(page.getByRole("main").getByPlaceholder("Ask Scout E2E")).toBeVisible();
  const home = await data<{ session: { bot_id: string; home: boolean } }>(request, ["chat", "sessions", "home", "--bot", BOT]);
  expect(home.session).toMatchObject({ bot_id: BOT, home: true });
});

test("bots: /bots/<unknown> shows a not-found screen with a way back to the bots, not a failure to retry", async ({ page }) => {
  await page.goto("/agents/nope");
  await expect(page.getByRole("heading", { name: "This bot does not exist" })).toBeVisible();
  await expect(page.getByText("The bot did not load")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0);

  await page.getByRole("button", { name: "Open Bots" }).click();
  await expect(page).toHaveURL(/\/agents$/);
  await expect(page.getByRole("heading", { name: "Agents", level: 1 })).toBeVisible();
});

/** The View menu's "Group by department": one table for each department, with its menu. */
async function grouped(page: Page) {
  await page.getByRole("button", { name: "View" }).click();
  await page.getByRole("menuitemcheckbox", { name: /Group by department/ }).click();
  await page.keyboard.press("Escape");
}

/** The folders of deleted bots in the temporary home's `bots/.trash`, by the id they had. */
async function trashed(request: APIRequestContext, id: string): Promise<string[]> {
  const { home } = await data<{ home: string }>(request, ["config", "show"]);
  const trash = join(home, "bots", ".trash");
  return existsSync(trash) ? readdirSync(trash).filter((name) => name.startsWith(`${id}.`)) : [];
}

test("bots: a row's menu deletes a bot after asking: it leaves the list and its folder is in bots/.trash", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Gone E2E", "--department", DEPARTMENT]);
  const before = await trashed(request, GONE);
  await page.goto("/agents");
  await expect(page.getByRole("button", { name: "Open Gone E2E" })).toBeVisible();

  await page.getByRole("button", { name: `Actions of ${GONE}` }).click();
  await page.getByRole("menuitem", { name: /^Delete/ }).click();
  const dialog = page.getByRole("dialog", { name: "Delete Gone E2E?" });
  await expect(dialog).toContainText("The bot directory moves to bots/.trash. Its chats stay.");
  // Asked, not yet done.
  expect((await data<{ id: string }>(request, ["bots", "show", "--", GONE])).id).toBe(GONE);
  await dialog.getByRole("button", { name: "Delete bot" }).click();

  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Open Gone E2E/ })).toHaveCount(0);
  const shown = await (await cli(request, ["bots", "show", "--", GONE])).json();
  expect(shown.ok).toBe(false);
  const after = await trashed(request, GONE);
  expect(after.length).toBe(before.length + 1);
});

// QA-05 N-05: the Delete bot dialog says what the box ticked or not does, in both languages, and the action is the one of the button.
for (const { locale, bin, gone, box } of [
  { locale: "en", bin: "The bot directory moves to bots/.trash. Its chats stay.", gone: "The bot directory is removed from the disk. Its chats stay.", box: /Delete for good/, delete: "Delete bot" },
  { locale: "vi", bin: "Thư mục của bot được chuyển vào bots/.trash. Các chat của nó vẫn còn.", gone: "Thư mục của bot bị xóa khỏi ổ đĩa. Các chat của nó vẫn còn.", box: /Xóa hẳn/, delete: "Xóa bot" },
] as const) {
  test(`bots: the Delete bot dialog text follows the Delete for good box (${locale})`, async ({ page, request }) => {
    await data(request, ["bots", "create", "--name", "Gone E2E", "--department", DEPARTMENT]);
    await page.addInitScript((value) => localStorage.setItem("vt-locale", value), locale);
    await page.goto("/agents");
    // The row's menu is named by the agent's id.
    await page.getByRole("button", { name: new RegExp(GONE) }).click();
    await page.getByRole("menuitem", { name: locale === "en" ? /^Delete/ : /^Xóa/ }).click();
    const dialog = page.getByRole("dialog", { name: /Gone E2E/ });
    await expect(dialog).toContainText(bin);
    await dialog.getByRole("checkbox", { name: box }).check();
    await expect(dialog).toContainText(gone);
    await expect(dialog).not.toContainText("bots/.trash");
    await dialog.getByRole("checkbox", { name: box }).uncheck();
    await expect(dialog).toContainText(bin);
    await expect(dialog).not.toContainText(gone);
    // The action is unchanged: Cancel keeps the bot.
    await dialog.getByRole("button", { name: locale === "en" ? "Cancel" : "Hủy" }).click();
    expect((await data<{ id: string }>(request, ["bots", "show", "--", GONE])).id).toBe(GONE);
  });
}

// QA-05 N-06: the bot Settings dialog has one button named Close (the footer's); the X in the corner is Close dialog.
for (const { locale, close, dialogClose } of [
  { locale: "en", close: "Close", dialogClose: "Close dialog" },
  { locale: "vi", close: "Đóng", dialogClose: "Đóng hộp thoại" },
] as const) {
  test(`bots: the Settings dialog has one button named Close (${locale})`, async ({ page, request }) => {
    await data(request, ["bots", "create", "--name", "Scout E2E", "--department", DEPARTMENT]);
    await page.addInitScript((value) => localStorage.setItem("vt-locale", value), locale);
    await page.goto(`/agents/${BOT}?tab=profile`);
    await page.getByRole("button", { name: locale === "en" ? /^Edit/ : /^Sửa/ }).first().click();
    const popup = page.getByRole("dialog");
    await expect(popup.getByRole("textbox").first()).toBeVisible();
    await expect(popup.getByRole("button", { name: close, exact: true })).toHaveCount(1);
    await expect(popup.getByRole("button", { name: dialogClose, exact: true })).toHaveCount(1);
    await popup.getByRole("button", { name: dialogClose, exact: true }).click();
    await expect(popup).toHaveCount(0);
  });
}

test("bots: Delete for good removes the folder and keeps nothing in bots/.trash", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Gone E2E", "--department", DEPARTMENT]);
  const before = await trashed(request, GONE);
  await page.goto("/agents");
  await page.getByRole("button", { name: `Actions of ${GONE}` }).click();
  await page.getByRole("menuitem", { name: /^Delete/ }).click();
  const dialog = page.getByRole("dialog", { name: "Delete Gone E2E?" });
  await dialog.getByRole("checkbox", { name: /Delete for good/ }).check();
  await dialog.getByRole("button", { name: "Delete for good" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Open Gone E2E/ })).toHaveCount(0);
  expect((await (await cli(request, ["bots", "show", "--", GONE])).json()).ok).toBe(false);
  expect((await trashed(request, GONE)).length).toBe(before.length);
});

test("bots: a department is made, renamed and removed from the Agents page", async ({ page, request }) => {
  await page.goto("/agents");
  await grouped(page);
  await page.getByRole("button", { name: "New department" }).click();
  const create = page.getByRole("dialog", { name: "New department" });
  await create.getByLabel("Name").fill("Ops E2E");
  await expect(create.getByLabel("Id")).toHaveValue(NEW_DEPARTMENT);
  await create.getByRole("button", { name: "Create department" }).click();
  await expect(create).toHaveCount(0);
  // An empty department is listed, so it can be renamed and removed.
  await expect(page.getByRole("heading", { name: "Ops E2E", level: 2 })).toBeVisible();
  expect(await data<{ name: string }>(request, ["departments", "show", "--", NEW_DEPARTMENT])).toMatchObject({ name: "Ops E2E" });

  await page.getByRole("button", { name: "Actions for Ops E2E" }).click();
  await page.getByRole("menuitem", { name: /Edit department/ }).click();
  const edit = page.getByRole("dialog", { name: "Edit Ops E2E" });
  await expect(edit.getByLabel("Name")).toHaveValue("Ops E2E");
  await edit.getByLabel("Name").fill("Operations E2E");
  await edit.getByRole("button", { name: "Save" }).click();
  await expect(edit).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Operations E2E", level: 2 })).toBeVisible();
  expect(await data<{ name: string }>(request, ["departments", "show", "--", NEW_DEPARTMENT])).toMatchObject({ name: "Operations E2E" });

  await page.getByRole("button", { name: "Actions for Operations E2E" }).click();
  await page.getByRole("menuitem", { name: /Delete department/ }).click();
  const remove = page.getByRole("dialog", { name: "Delete Operations E2E?" });
  await remove.getByRole("button", { name: "Delete department" }).click();
  await expect(remove).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Operations E2E", level: 2 })).toHaveCount(0);
  expect((await (await cli(request, ["departments", "show", "--", NEW_DEPARTMENT])).json()).ok).toBe(false);
});

test("bots: the sidebar shows no age of days for a bot with no messages", async ({ page, request }) => {
  await data(request, ["bots", "create", "--name", "Scout E2E", "--department", DEPARTMENT]);
  // Its Home chat exists and holds no message.
  await data(request, ["chat", "sessions", "home", "--bot", BOT]);
  await page.goto("/agents");
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  const row = nav.getByRole("link", { name: /Scout E2E/ }).first();
  await expect(row).toBeVisible();
  // A bot with no message is not shown as days old: its age is how long ago its Home chat began, never the days since 1970.
  await expect(row).not.toContainText(/\d+d\b/);
  await expect(nav).not.toContainText(/\b\d+d\b/);
  await page.screenshot({ path: "test-results/workspace/sidebar-no-messages.png" });
});
