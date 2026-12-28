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

/** Opens the settings dialog of an agent from its page (the dock's settings open that page, SH-20). */
async function openConfig(page: Page, id: string) {
  await page.goto(`/agents/${id}?tab=profile`);
  await page.getByRole("button", { name: /^Edit/ }).first().click();
  // the footer (Save, Close) sits beside the test id of the body, so the dialog is found by its role
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("tab", { name: "General" }).click();
  await expect(dialog.getByText("Template", { exact: true })).toBeVisible();
  return dialog;
}

test("create an agent from a template: New agent opens the Agents page's dialog, the nav lists it", async ({ page, request }) => {
  // No id is typed: the command makes it from the template's name (D-130).
  const id = "quant-researcher";
  await purge(request, id);
  try {
    // New agent opens `/agents?new=1` (SH-07); the dock stays closed (SH-19).
    await page.goto("/");
    await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "New agent" }).click();
    await expect(page).toHaveURL(/\/agents\?new=1$/);
    const dialog = page.getByRole("dialog", { name: "New agent" });
    await dialog.getByLabel("Search roles").fill("Quant");
    await dialog.getByRole("radio", { name: /Quant Researcher/ }).click();
    await expect(dialog.getByLabel("Bot id")).toHaveCount(0);
    await dialog.getByRole("button", { name: "Create", exact: true }).click();

    await expect(page).toHaveURL(new RegExp(`/agents/${id}\\?created=1`));
    await expect(page.getByTestId("bot-dock")).toHaveCount(0);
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

test("edit in popup: AGENTS.md and SOUL.md are saved, the skills are read only; a second tab's edit shows the conflict banner", async ({ page, context, request }) => {
  const id = "cfg-e2e";
  await purge(request, id);
  await data(request, ["bots", "create", id, "--name", "Config E2E"]);
  try {
    await page.goto("/");
    let dialog = await openConfig(page, id);

    await dialog.getByRole("tab", { name: "AGENTS.md" }).click();
    const agents = dialog.getByRole("textbox", { name: "AGENTS.md" });
    await agents.fill(`${await agents.inputValue()}\nRule: answer in one paragraph.\n`);
    await dialog.getByRole("tab", { name: "SOUL.md" }).click();
    await dialog.getByRole("textbox", { name: "SOUL.md" }).fill("Dry and exact.");
    await dialog.getByRole("tab", { name: "Skills" }).click();
    await expect(dialog.getByText("Shared and built-in skills are read-only here.", { exact: false })).toBeVisible();
    await expect(dialog.getByRole("textbox")).toHaveCount(0);
    await dialog.getByRole("button", { name: "Save", exact: true }).click();
    // Everything was written, so the popup closes.
    await expect(dialog).toBeHidden();

    const saved = await data<Profile>(request, ["bots", "profile", "show", "--", id]);
    expect(saved.files["AGENTS.md"].text).toContain("Rule: answer in one paragraph.");
    expect(saved.files["SOUL.md"].text).toBe("Dry and exact.");

    // reopening shows the edits
    dialog = await openConfig(page, id);
    await dialog.getByRole("tab", { name: "SOUL.md" }).click();
    await expect(dialog.getByRole("textbox", { name: "SOUL.md" })).toHaveValue("Dry and exact.");

    // a second tab edits AGENTS.md first; the first tab must not overwrite it
    await dialog.getByRole("tab", { name: "AGENTS.md" }).click();
    const mine = dialog.getByRole("textbox", { name: "AGENTS.md" });
    await mine.fill("My text from the first tab.");
    const other = await context.newPage();
    await other.goto("/");
    const otherDialog = await openConfig(other, id);
    await otherDialog.getByRole("tab", { name: "AGENTS.md" }).click();
    await otherDialog.getByRole("textbox", { name: "AGENTS.md" }).fill("Text from the second tab.");
    await otherDialog.getByRole("button", { name: "Save", exact: true }).click();
    await expect(otherDialog).toBeHidden();
    await other.close();

    await dialog.getByRole("button", { name: "Save", exact: true }).click();
    await expect(dialog.getByText("AGENTS.md changed on disk since you opened it", { exact: true })).toBeVisible();
    const after = await data<Profile>(request, ["bots", "profile", "show", "--", id]);
    expect(after.files["AGENTS.md"].text).toContain("Text from the second tab.");
    expect(after.files["AGENTS.md"].text).not.toContain("My text from the first tab.");
  } finally {
    await purge(request, id);
  }
});

test("the dock's gear opens the agent's page, whose Settings tab has the model and effort lists", async ({ page, request }) => {
  const id = "cfg-same-e2e";
  await purge(request, id);
  await data(request, ["bots", "create", id, "--name", "Same Dialog E2E", "--harness", "claude"]);
  try {
    // The dock's gear opens the agent's page, not a popup (SH-20).
    await page.goto("/");
    await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: /Same Dialog E2E/ }).first().click();
    const dock = page.getByTestId("bot-dock");
    await expect(dock.getByRole("combobox", { name: "Session" })).toBeVisible();
    await dock.getByRole("button", { name: "Agent settings" }).click();
    await expect(page).toHaveURL(new RegExp(`/agents/${id}`));
    await expect(page.getByRole("dialog")).toHaveCount(0);

    // The Settings tab holds the lists of the harness: every level it has after the harness's own, never a fixed three.
    const levels = (await data<{ items: string[] }>(request, ["chat", "reasoning", "claude"])).items;
    await page.goto(`/agents/${id}?tab=settings`);
    const main = page.getByRole("main");
    await main.getByRole("combobox", { name: "Effort" }).click();
    await expect(page.getByRole("option")).toHaveText(["Harness default", ...levels]);
    await page.keyboard.press("Escape");
    await main.getByRole("combobox", { name: "Model" }).click();
    expect(await page.getByRole("option").count()).toBeGreaterThan(1);
  } finally {
    await purge(request, id);
  }
});
