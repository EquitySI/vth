import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

// The agents screens (UX-08j, UX11-34, UX11-35): the agent's page and its tabs in the address, the harness in its header,
// Settings' inline form, New session with a harness, its search and Renew Home, the Skills tab's switch, Install box
// and the confirm card of a shared skill, the Agents list, hiring and the avatar, the chat composer's slash menu, and the
// Agent Dock's width on the sidebar's separator. Everything runs on the real server;
// `make web-e2e` turns every harness off except a fake `claude`.

// The bot the dock and chat specs talk to (fake claude); the page tests make their own bot and remove it after.
const BOT = process.env.VT_E2E_BOT ?? "analyst-e2e";
const AGENT = "agent-e2e";
const AGENT_NAME = "Agent E2E";
const SKILL = "weekly-e2e";
const SKILL_MD = `---\nname: ${SKILL}\ndescription: Write the weekly note of the e2e run.\n---\n# Weekly note\n\nOne paragraph.\n`;

async function data<T>(request: APIRequestContext, argv: string[], stdin?: string): Promise<T> {
  const response = stdin === undefined ? await cli(request, argv) : await request.post("/api/v1/cli", { data: { argv, stdin } });
  const body = await response.json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

async function clean(request: APIRequestContext) {
  await cli(request, ["bots", "shared-skills", "delete", "--", SKILL]).catch(() => undefined);
  await cli(request, ["bots", "delete", "--purge", "--", AGENT]).catch(() => undefined);
}

const tabs = (page: Page) => page.getByRole("tablist", { name: "Agent" });

test.describe("the agent's page", () => {
  test.beforeEach(async ({ request }) => {
    await clean(request);
    await data(request, ["bots", "create", "--name", AGENT_NAME, "--harness", "claude"]);
  });

  test.afterEach(async ({ request }) => {
    await clean(request);
  });

  test("agents: five tabs in the address, the harness in the header, Settings' inline form, and New session with the one picked", async ({ page, request }) => {
    await page.goto(`/agents/${AGENT}`);
    await expect(page.getByRole("heading", { name: AGENT_NAME, level: 1 })).toBeVisible();
    await expect(tabs(page).getByRole("tab")).toHaveText([/^Home/, /^Sessions/, /^Schedules/, /^Skills/, /^Settings/]);
    await expect(page.getByRole("button", { name: /^Harness: Claude Code/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Needs you", level: 2 })).toBeVisible();

    for (const [name, tab] of [["Schedules", "schedules"], ["Skills", "skills"], ["Sessions", "sessions"], ["Settings", "settings"]] as const) {
      await tabs(page).getByRole("tab", { name: new RegExp(`^${name}`) }).click();
      await expect(page).toHaveURL(new RegExp(`/agents/${AGENT}\\?tab=${tab}$`));
    }
    await tabs(page).getByRole("tab", { name: "Home" }).click();
    await expect(page).toHaveURL(new RegExp(`/agents/${AGENT}$`));

    // Settings: the inline form saves only what changed; Revert puts back what was typed.
    await page.goto(`/agents/${AGENT}?tab=settings`);
    const what = page.getByRole("textbox", { name: "What it does" });
    await what.fill("Checks the fees every week.");
    await page.getByRole("button", { name: "Revert" }).click();
    await expect(what).toHaveValue("");
    await what.fill("Checks the fees every week.");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Saved.")).toBeVisible();
    expect((await data<{ description: string }>(request, ["bots", "show", "--", AGENT])).description).toBe("Checks the fees every week.");

    // New session lists the harnesses, the ones not ready cannot be picked, and claude starts a session of the agent.
    // The page's button; the Agent Dock has a New session of its own.
    await page.getByRole("main").getByRole("button", { name: "New session" }).click();
    await expect(page.getByRole("menuitem", { name: /codex/i })).toHaveAttribute("aria-disabled", "true");
    await page.getByRole("menuitem", { name: /claude/i }).click();
    // It opens in the Sessions tab, the chat of this agent.
    await expect(page).toHaveURL(new RegExp(`/agents/${AGENT}\\?tab=sessions&session=`));
    const id = new URL(page.url()).searchParams.get("session")!;
    const made = await data<{ session: { bot_id: string; harness: string } }>(request, ["chat", "sessions", "show", "--", id]);
    expect(made.session).toMatchObject({ bot_id: AGENT, harness: "claude" });
  });

  test("agents: the New session menu searches the sessions and renews Home after asking; the Sessions tab is the agent's chat", async ({ page, request }) => {
    const before = await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", AGENT]);
    await page.goto(`/agents/${AGENT}?tab=sessions`);
    await expect(page.getByRole("tablist", { name: `Chats with ${AGENT_NAME}` }).getByRole("tab", { name: "Home" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("main").getByLabel("Message", { exact: true })).toBeEnabled();

    await page.goto(`/agents/${AGENT}`);
    await page.getByRole("main").getByRole("button", { name: "New session" }).click();
    await page.getByRole("searchbox", { name: "Search sessions" }).fill("nothing like it");
    await expect(page.getByText("No session matches")).toBeVisible();
    await page.getByRole("searchbox", { name: "Search sessions" }).fill("");
    await page.getByRole("menuitem", { name: /Renew Home session/ }).click();
    const ask = page.getByRole("dialog", { name: `Renew the Home session of ${AGENT_NAME}?` });
    await ask.getByRole("button", { name: "Renew Home" }).click();
    await expect(page.getByText(`Home renewed`, { exact: true })).toBeVisible();
    const after = await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", AGENT]);
    expect(after.session.id).not.toBe(before.session.id);
  });

  test("agents: a colour of one's own is drawn on the page, in the list and in the left bar, and stays after a reload", async ({ page, request }) => {
    await page.goto(`/agents/${AGENT}`);
    const trigger = page.getByRole("button", { name: `Change the avatar of ${AGENT_NAME}` }).first();
    await trigger.click();
    const picker = page.getByRole("dialog", { name: "Avatar" });
    await expect(picker.getByRole("radio", { name: "Your own colour" })).toBeVisible();
    // The browser's own colour field, which the swatch opens, has no size on the page.
    await picker.locator("input[type=color]").fill("#2f6f9f", { force: true });
    await expect(picker.getByRole("radio", { name: "Your own colour" })).toBeChecked();
    await expect.poll(async () => (await data<{ custom: string | null }>(request, ["bots", "avatar", "--", AGENT])).custom).toBe("#2f6f9f");
    await page.reload();
    const own = "rgb(47, 111, 159)";
    await expect(trigger.locator("[data-custom]")).toHaveCSS("background-color", own);
    await expect(page.getByRole("link", { name: new RegExp(AGENT_NAME) }).locator("[data-custom]").first()).toHaveCSS("background-color", own);
    await page.goto("/agents");
    await expect(page.getByRole("table", { name: "Agents" }).locator("[data-custom]")).toHaveCSS("background-color", own);
  });

  test("agents: a question the agent asked needs you, and opens its chat", async ({ page, request }) => {
    const id = (await data<{ session: { id: string } }>(request, ["chat", "sessions", "home", "--bot", AGENT])).session.id;
    await page.goto(`/chat?session=${id}`);
    // The fake harness answers with the prompt, so its answer ends with this question.
    await chat(page).getByLabel("Message", { exact: true }).fill("Shall I hedge the book?");
    await chat(page).getByRole("button", { name: "Send" }).click();
    await expect(chat(page).getByText("echo: Shall I hedge the book?")).toBeVisible({ timeout: 30_000 });
    await page.goto(`/agents/${AGENT}`);
    const row = page.getByRole("list", { name: "What needs you" }).getByRole("listitem");
    await expect(row).toContainText("Question");
    await expect(row).toContainText("echo: Shall I hedge the book?");
    await row.getByRole("button", { name: "Open Asks you something" }).click();
    await expect(page).toHaveURL(new RegExp(`session=${id}`));
  });

  test("agents: the Skills tab writes the install prompt, shares a skill after its card, and deletes the shared one after asking", async ({ page, request }) => {
    await data(request, ["bots", "skills", "set", AGENT, SKILL, "-"], SKILL_MD);
    await page.goto(`/agents/${AGENT}?tab=skills`);
    const list = page.getByRole("list", { name: "Skills" });
    await expect(list.getByText(SKILL, { exact: true }).first()).toBeVisible();

    // The switch turns the skill off for this agent only.
    const own = list.getByRole("switch", { name: SKILL });
    await expect(own).toBeChecked();
    await own.click();
    await expect(own).not.toBeChecked();
    await expect.poll(async () => (await data<{ items: { name: string; enabled: boolean }[] }>(request, ["bots", "skills", "list", AGENT])).items.find((item) => item.name === SKILL)?.enabled).toBe(false);
    await own.click();
    await expect(own).toBeChecked();

    // Install: a name, and the prompt to send to the agent.
    await page.getByRole("textbox", { name: "Skill name" }).fill("fee-check");
    await expect(page.getByText("Install a skill named fee-check with this SKILL.md", { exact: false })).toBeVisible();
    await expect(page.getByRole("button", { name: `Ask ${AGENT_NAME} now` })).toBeEnabled();

    // Share: the card asks first; nothing is written until Share with all.
    await list.getByRole("button", { name: `Actions of ${SKILL}` }).click();
    await page.getByRole("menuitem", { name: /Share with all agents/ }).click();
    await expect(page.getByText("Share this skill with all agents?")).toBeVisible();
    expect((await data<{ items: { name: string }[] }>(request, ["bots", "shared-skills", "list"])).items.map((item) => item.name)).not.toContain(SKILL);
    await page.getByRole("button", { name: "Share with all" }).click();
    await expect(page.getByText(`${SKILL} is shared with all agents`)).toBeVisible();
    expect((await data<{ items: { name: string }[] }>(request, ["bots", "shared-skills", "list"])).items.map((item) => item.name)).toContain(SKILL);

    // The shared copy is hidden by the agent's own; deleting it for all agents asks first.
    await expect(list.getByText("Overridden by own")).toBeVisible();
    await list.getByRole("button", { name: `Actions of ${SKILL}, shared` }).click();
    await page.getByRole("menuitem", { name: /Delete for all agents/ }).click();
    const dialog = page.getByRole("dialog", { name: `Delete the shared skill ${SKILL}?` });
    await dialog.getByRole("button", { name: "Delete for all agents" }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText(`${SKILL} is deleted for all agents`)).toBeVisible();
    expect((await data<{ items: { name: string }[] }>(request, ["bots", "shared-skills", "list"])).items.map((item) => item.name)).not.toContain(SKILL);
    // The agent's own copy stays.
    expect((await data<{ items: { name: string }[] }>(request, ["bots", "skills", "list", AGENT])).items.map((item) => item.name)).toContain(SKILL);
  });
});

// The Agents list (UX11-34): the table with each agent's status, the selection bar's Turn off, Hire with a template's
// harness, and New agent with a picture cropped to PNG in the browser, which `bots avatar --read` gives back.
const HIRED = "paper-trader";
const PICTURED = "picture-e2e";
// A 4x4 red PNG: the browser reads it, crops it and draws a new PNG.
const RED_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEElEQVR4nGP4z8AARwzEcQCukw/x0F8jngAAAABJRU5ErkJggg==",
  "base64",
);

test.describe("the agents list", () => {
  const cleanList = async (request: APIRequestContext) => {
    await clean(request);
    for (const id of [HIRED, PICTURED]) {
      await cli(request, ["bots", "delete", "--purge", "--", id]).catch(() => undefined);
    }
  };

  test.beforeEach(async ({ request }) => {
    await cleanList(request);
    await data(request, ["bots", "create", "--name", AGENT_NAME, "--harness", "claude"]);
  });

  test.afterEach(async ({ request }) => {
    await cleanList(request);
  });

  test("agents: the table finds an agent, and the selection bar turns it off and on", async ({ page, request }) => {
    await page.goto("/agents");
    const table = page.getByRole("table", { name: "Agents" });
    await expect(table.getByRole("button", { name: `Open ${AGENT_NAME}` })).toBeVisible();
    await page.getByRole("searchbox", { name: "Search agents" }).fill("Agent E2E");
    await expect(table.getByRole("row")).toHaveCount(2);
    const row = table.getByRole("row").filter({ has: page.getByRole("button", { name: `Open ${AGENT_NAME}` }) });
    await expect(row.getByText("Idle", { exact: true })).toBeVisible();

    await row.getByRole("checkbox", { name: `Select ${AGENT_NAME}` }).check();
    const bar = page.getByRole("toolbar", { name: "Selected rows" });
    await expect(bar.getByText("1 selected")).toBeVisible();
    await bar.getByRole("button", { name: "Turn off" }).click();
    await expect(row.getByText("Off", { exact: true })).toBeVisible();
    expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", AGENT])).enabled).toBe(false);

    await row.getByRole("checkbox", { name: `Select ${AGENT_NAME}` }).check();
    await bar.getByRole("button", { name: "Turn on" }).click();
    await expect(row.getByText("Idle", { exact: true })).toBeVisible();
    expect((await data<{ enabled: boolean }>(request, ["bots", "show", "--", AGENT])).enabled).toBe(true);
  });

  test("agents: Hire from templates hires the role picked on its own harness, and a role not available says why", async ({ page, request }) => {
    await page.goto("/agents");
    await page.getByRole("button", { name: "Hire from templates" }).click();
    await expect(page.getByRole("heading", { name: "Hire from templates", level: 2 })).toBeVisible();
    await expect(page.getByRole("group", { name: "Compliance" })).toContainText("Not available yet");

    await page.getByRole("button", { name: "Pick one" }).click();
    await page.getByRole("button", { name: /Paper Trader/, pressed: false }).click();
    await page.getByRole("toolbar", { name: "Selected rows" }).getByRole("button", { name: "Hire 1" }).click();
    const dialog = page.getByRole("dialog", { name: "Hire 1 agent" });
    await dialog.getByRole("button", { name: "Hire 1 agent" }).click();
    await expect(page.getByRole("dialog", { name: "Team hired" })).toBeVisible();
    await page.getByRole("button", { name: "Open the team" }).click();
    await expect(page.getByRole("table", { name: "Agents" }).getByRole("button", { name: "Open Paper Trader" })).toBeVisible();

    const hired = await data<{ name: string; template: string | null; harness: { name: string } }>(request, ["bots", "show", "--", HIRED]);
    expect(hired).toMatchObject({ name: "Paper Trader", template: HIRED, harness: { name: "claude" } });
  });

  test("agents: New agent says a taken name, and keeps a picture cropped to PNG in the browser", async ({ page, request }) => {
    await page.goto("/agents");
    await page.getByRole("button", { name: "New agent", exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "New agent" });
    await dialog.getByRole("radio", { name: "Blank" }).click();
    await dialog.getByRole("button", { name: "Continue" }).click();
    const name = dialog.getByRole("textbox", { name: "Name" });
    await name.fill(AGENT_NAME.toLowerCase());
    await expect(dialog.getByText("An agent with this name already exists. Pick another name.")).toBeVisible();
    await name.fill("Picture E2E");

    await dialog.getByRole("button", { name: "Change the avatar of Picture E2E" }).click();
    await page.getByLabel("Picture file").setInputFiles({ name: "red.png", mimeType: "image/png", buffer: RED_PNG });
    const picker = page.getByRole("dialog", { name: "Avatar" });
    await picker.getByRole("button", { name: "Save", exact: true }).click();
    // Save applies the picture; the picker stays open on its marks until Escape.
    await expect(picker.getByRole("group", { name: "Crop the picture" })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(picker).toHaveCount(0);
    await name.press("Control+Enter");

    await expect(page).toHaveURL(new RegExp(`/agents/${PICTURED}\\?created=1$`));
    const avatar = await data<{ picture: { mime: string; base64: string } | null }>(request, ["bots", "avatar", "--read", "--", PICTURED]);
    expect(avatar.picture?.mime).toBe("image/png");
    expect(Buffer.from(avatar.picture?.base64 ?? "", "base64").subarray(1, 4).toString()).toBe("PNG");

    await page.goto("/agents");
    const row = page.getByRole("row").filter({ has: page.getByRole("button", { name: "Open Picture E2E" }) });
    await expect(row.locator("img[src^='data:image/png;base64,']")).toHaveCount(1);
  });
});

/** The Chat page itself; the Bot Dock beside it has a message box of its own. */
const chat = (page: Page) => page.locator("main");

test("agents: the slash menu lists the seven app commands, the harness submenu says what is ready, and /help runs here", async ({ page, request }) => {
  const made = await data<{ id: string }>(request, ["chat", "sessions", "new", "--bot", BOT, "--title", "Slash e2e"]);
  await page.goto(`/chat?session=${made.id}`);
  const box = chat(page).getByLabel("Message", { exact: true });
  await expect(box).toBeEnabled();

  await box.fill("/");
  const menu = page.getByRole("listbox", { name: "App commands" });
  await expect(menu.getByRole("option")).toHaveCount(7);
  await expect(menu.getByRole("option")).toHaveText([/\/skills/, /\/harness/, /\/new/, /\/model/, /\/effort/, /\/clear/, /\/help/]);

  await box.fill("/harness ");
  const harnesses = page.getByRole("listbox", { name: "/harness" });
  await expect(harnesses.getByRole("option", { name: /Claude/ })).toContainText("Current");
  const codex = harnesses.getByRole("option", { name: /Codex/ });
  await expect(codex).toContainText("Not available: turned off in Settings");
  await expect(codex).toHaveAttribute("aria-disabled", "true");

  // /help runs in the page: the harness gets nothing.
  await box.fill("/help");
  await box.press("Enter");
  await expect(chat(page).getByText(/App commands: \/skills/)).toBeVisible();
  await expect(box).toHaveValue("");
  const shown = await data<{ messages: unknown[] }>(request, ["chat", "sessions", "show", "--", made.id]);
  expect(shown.messages).toHaveLength(0);
});

test("agents: the dock's width is 560 at first, the arrow keys move it by 16 or 64, it stays, and Maximize fills the page", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  await page.addInitScript((bot) => {
    if (!sessionStorage.getItem("seeded")) {
      localStorage.setItem("vt-dock", JSON.stringify({ open: true, width: 560, bot, sessionByBot: {}, sendContext: true }));
      sessionStorage.setItem("seeded", "1");
    }
  }, BOT);
  await page.goto("/");
  const dock = page.getByTestId("bot-dock");
  // The workspace draws the panel (SH-01): its width is the dock's, border included.
  const panel = page.getByRole("complementary", { name: "Agent Dock" });
  const edge = page.getByRole("separator", { name: "Chat panel width" });
  await expect(edge).toHaveAttribute("aria-valuenow", "560");
  await expect(edge).toHaveAttribute("aria-valuemin", "360");
  expect(Math.round((await panel.boundingBox())!.width)).toBe(560);

  await edge.focus();
  await page.keyboard.press("ArrowLeft");
  await expect(edge).toHaveAttribute("aria-valuenow", "576");
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(edge).toHaveAttribute("aria-valuenow", "640");
  await page.keyboard.press("ArrowRight");
  await expect(edge).toHaveAttribute("aria-valuenow", "624");
  expect(Math.round((await panel.boundingBox())!.width)).toBe(624);

  // The width is kept for the next visit.
  await page.reload();
  await expect(edge).toHaveAttribute("aria-valuenow", "624");

  // Home is the narrowest, End the widest that leaves the page 640 px, a double press the default.
  await edge.focus();
  await page.keyboard.press("Home");
  await expect(edge).toHaveAttribute("aria-valuenow", "360");
  await page.keyboard.press("End");
  const widest = Number(await edge.getAttribute("aria-valuemax"));
  await expect(edge).toHaveAttribute("aria-valuenow", String(widest));
  expect(widest).toBeLessThanOrEqual(960);
  await edge.dblclick();
  await expect(edge).toHaveAttribute("aria-valuenow", "560");

  // Maximize gives the dock the page; Escape gives it back.
  await dock.getByRole("button", { name: "Maximize" }).click();
  await expect(dock).toHaveAttribute("data-mode", "maximized");
  await expect(edge).toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(dock).toHaveAttribute("data-mode", "beside");
  await expect(edge).toHaveAttribute("aria-valuenow", "560");

  // Below 1 024 px the web is the app (SH-13): Chat and Agents, and no dock.
  await page.setViewportSize({ width: 800, height: 900 });
  await expect(page).toHaveURL(/\/chat$/);
  await expect(dock).toHaveCount(0);
  await expect(edge).toHaveCount(0);
});
