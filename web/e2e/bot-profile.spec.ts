import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import { cli } from "./cli";

async function data<T>(request: APIRequestContext, argv: string[]): Promise<T> {
  const body = await (await cli(request, argv)).json();
  expect(body.ok, JSON.stringify(body.error)).toBe(true);
  return body.data as T;
}

interface Profile {
  template: string | null;
  files: Record<"AGENTS.md" | "SOUL.md" | "MEMORY.md", { text: string }>;
  skills: { name: string; source: string }[];
}

const purge = (request: APIRequestContext, id: string) => cli(request, ["bots", "delete", "--purge", "--", id]);

/** Opens the settings popup of the bot the dock shows. */
async function openConfig(page: Page, botLabel: RegExp) {
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: botLabel }).first().click();
  const dock = page.getByTestId("bot-dock");
  await expect(dock.getByRole("combobox", { name: "Session" })).toBeVisible();
  await dock.getByRole("button", { name: "Agent settings" }).click();
  // the footer (Save, Close) sits beside the test id of the body, so the dialog is found by its role
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByTestId("config-template")).toBeVisible();
  return dialog;
}

test("create bot from template: the nav lists it, the dock opens on its Home", async ({ page, request }) => {
  // No id is typed: the command makes it from the template's name (D-130).
  const id = "quant-researcher";
  await purge(request, id);
  try {
    await page.goto("/");
    await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "New agent" }).click();
    await page.getByRole("radio", { name: /Quant Researcher/ }).click();
    await expect(page.getByLabel("Bot id")).toHaveCount(0);
    await page.getByRole("button", { name: "Create bot" }).click();

    const dock = page.getByTestId("bot-dock");
    await expect(dock).toBeVisible();
    await expect(dock.getByRole("combobox", { name: "Session" })).toContainText("Home");
    await expect(page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: /Quant Researcher/ })).toBeVisible();

    const profile = await data<Profile>(request, ["bots", "profile", "show", "--", id]);
    const template = await data<{ agents_md: string }>(request, ["bots", "templates", "show", "--", "quant-researcher"]);
    expect(profile.template).toBe("quant-researcher");
    expect(profile.files["AGENTS.md"].text.trim()).toBe(template.agents_md.trim());
    const own = profile.skills.filter((s) => s.source === "own").map((s) => s.name);
    expect(own).toEqual(expect.arrayContaining(["alpha-ideas", "explain-run"]));
  } finally {
    await purge(request, id);
  }
});

test("edit in popup: AGENTS.md, SOUL.md and a skill are saved; a second tab's edit shows the conflict banner", async ({ page, context, request }) => {
  const id = "cfg-e2e";
  await purge(request, id);
  await data(request, ["bots", "create", id, "--name", "Config E2E"]);
  try {
    await page.goto("/");
    let dialog = await openConfig(page, /Config E2E/);

    await dialog.getByRole("tab", { name: "AGENTS.md" }).click();
    const agents = dialog.getByRole("textbox", { name: "AGENTS.md" });
    await agents.fill(`${await agents.inputValue()}\nRule: answer in one paragraph.\n`);
    await dialog.getByRole("tab", { name: "SOUL.md" }).click();
    await dialog.getByRole("textbox", { name: "SOUL.md" }).fill("Dry and exact.");
    await dialog.getByRole("tab", { name: "Skills" }).click();
    await dialog.getByRole("textbox", { name: "Skill name" }).fill("e2e-skill");
    await dialog.getByRole("button", { name: "Add skill" }).click();
    await dialog.getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialog.getByRole("status")).toHaveText("Saved");

    const saved = await data<Profile>(request, ["bots", "profile", "show", "--", id]);
    expect(saved.files["AGENTS.md"].text).toContain("Rule: answer in one paragraph.");
    expect(saved.files["SOUL.md"].text).toBe("Dry and exact.");
    expect(saved.skills.some((s) => s.name === "e2e-skill" && s.source === "own")).toBe(true);

    // reopening shows the edits
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    dialog = await openConfig(page, /Config E2E/);
    await dialog.getByRole("tab", { name: "SOUL.md" }).click();
    await expect(dialog.getByRole("textbox", { name: "SOUL.md" })).toHaveValue("Dry and exact.");

    // a second tab edits AGENTS.md first; the first tab must not overwrite it
    await dialog.getByRole("tab", { name: "AGENTS.md" }).click();
    const mine = dialog.getByRole("textbox", { name: "AGENTS.md" });
    await mine.fill("My text from the first tab.");
    const other = await context.newPage();
    await other.goto("/");
    const otherDialog = await openConfig(other, /Config E2E/);
    await otherDialog.getByRole("tab", { name: "AGENTS.md" }).click();
    await otherDialog.getByRole("textbox", { name: "AGENTS.md" }).fill("Text from the second tab.");
    await otherDialog.getByRole("button", { name: "Save", exact: true }).click();
    await expect(otherDialog.getByRole("status")).toHaveText("Saved");
    await other.close();

    await dialog.getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialog.getByRole("alert").filter({ hasText: "changed on disk" })).toBeVisible();
    const after = await data<Profile>(request, ["bots", "profile", "show", "--", id]);
    expect(after.files["AGENTS.md"].text).toContain("Text from the second tab.");
    expect(after.files["AGENTS.md"].text).not.toContain("My text from the first tab.");
  } finally {
    await purge(request, id);
  }
});

/** What the General tab offers for the engine: the kind of control the model is, its options, and the reasoning levels. */
async function engineLists(page: Page, dialog: ReturnType<Page["getByRole"]>) {
  const model = dialog.getByLabel("Model");
  await expect(model).toBeEnabled();
  await page.waitForLoadState("networkidle");
  const modelKind = await model.evaluate((node) => node.tagName.toLowerCase());
  const models = modelKind === "select" ? await model.locator("option").allTextContents() : [];
  const reasoning = dialog.getByLabel("Reasoning");
  const levels = (await reasoning.count()) === 0 ? [] : await reasoning.locator("option").allTextContents();
  return { title: await dialog.getByRole("heading", { level: 2 }).textContent(), modelKind, models, levels };
}

test("the bot's page and the dock's gear open the same Settings dialog with the same model and reasoning lists", async ({ page, request }) => {
  const id = "cfg-same-e2e";
  await purge(request, id);
  await data(request, ["bots", "create", id, "--name", "Same Dialog E2E", "--harness", "claude"]);
  try {
    // The dock's gear.
    await page.goto("/");
    const fromDock = await engineLists(page, await openConfig(page, /Same Dialog E2E/));
    await page.keyboard.press("Escape");

    // The bot's page: Settings, Profile, Edit opens the dialog; its General tab holds the lists.
    await page.goto(`/agents/${id}?tab=profile`);
    await page.getByRole("button", { name: /^Edit/ }).first().click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("tab", { name: "General" }).click();
    await expect(dialog.getByTestId("config-template")).toBeVisible();
    const fromPage = await engineLists(page, dialog);

    expect(fromPage).toEqual(fromDock);
    // Model is a list unless the harness cannot name its models; a fixed low, medium, high is never the reasoning list.
    if (fromPage.modelKind === "select") expect(fromPage.models.length).toBeGreaterThan(1);
    expect(fromPage.levels).not.toEqual(["Platform default", "low", "medium", "high"]);
  } finally {
    await purge(request, id);
  }
});
