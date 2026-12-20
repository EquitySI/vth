import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { type Envelope, setTransport } from "../src/api/transport";
import { BotConfigDialog } from "../src/components/bots/BotConfigDialog";
import { DeviceProvider } from "../src/design/primitives";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST, FIXTURE_MEMORY_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// QA-04 BUG-12: the dock's gear and the bot's page open one Settings dialog. Its Model is a list from the harness
// (`chat models`), its Reasoning the harness's own levels (`chat reasoning`); only a harness whose list cannot be read
// takes a typed model.

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const file = (text: string) => ({ text, bytes: text.length, sha256: "a".repeat(64), default: false });
const PROFILE = {
  bot: "analyst",
  template: null,
  files: { "AGENTS.md": file("# Analyst"), "SOUL.md": file("Calm."), "MEMORY.md": file("# Memory") },
  skills: [],
};
const MODELS = [
  { id: "sonnet", name: "Claude Sonnet", is_default: true },
  { id: "opus", name: "Claude Opus", is_default: false },
  { id: "haiku", name: "haiku", is_default: false },
];
// Levels no fixed list holds: the page must show what the harness says, not low, medium and high.
const LEVELS = ["minimal", "deep"];

interface Harness {
  models?: Envelope;
  reasoning?: Envelope;
}
const calls: string[][] = [];

function install(harness: Harness = {}) {
  calls.length = 0;
  setTransport({
    async run(argv) {
      calls.push(argv);
      if (starts(argv, "chat", "models")) return harness.models ?? ok({ harness: argv[2], items: MODELS, source: "cli" });
      if (starts(argv, "chat", "reasoning")) return harness.reasoning ?? ok({ harness: argv[2], model: null, items: LEVELS, source: "cli" });
      if (starts(argv, "chat", "harnesses")) {
        return ok({ items: [{ name: "claude", display_name: "Claude", status: "ready", detected: true, path: null, version: null, enabled: true, default_model: "", extra_args: [] }] });
      }
      if (starts(argv, "bots", "profile", "show")) return ok(PROFILE);
      if (starts(argv, "bots", "memory", "list")) return ok(FIXTURE_MEMORY_LIST);
      if (starts(argv, "bots", "skills", "list")) return ok({ bot_id: "analyst", items: [] });
      if (starts(argv, "bots", "show")) return ok(FIXTURE_BOT_ANALYST);
      if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
      if (starts(argv, "bots", "edit")) return ok(FIXTURE_BOT_ANALYST);
      if (starts(argv, "departments", "list")) return ok(FIXTURE_DEPARTMENTS_LIST);
      if (starts(argv, "bots", "schedules", "board")) return ok(FIXTURE_SCHEDULES_BOARD);
      if (starts(argv, "chat", "sessions")) return ok({ items: [], total: 0 });
      return ok({});
    },
    stream() {
      throw new Error("no stream");
    },
  });
}

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
const optionTexts = (select: HTMLElement) => within(select).getAllByRole("option").map((option) => option.textContent);

/** The dialog as the dock opens it: from the bot's row. */
function openFromDock() {
  render(
    <QueryClientProvider client={client()}>
      <BotConfigDialog bot={FIXTURE_BOT_ANALYST} onClose={() => undefined} />
    </QueryClientProvider>,
  );
}

/** The dialog as the bot's page opens it: its Settings button. */
async function openFromPage() {
  render(
    <QueryClientProvider client={client()}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={["/agents/analyst?tab=profile"]}>
          <Routes>
            <Route path="/agents/:id" element={<BotWorkspace />} />
          </Routes>
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
  // The page opens the dialog from Settings, Profile, Edit; its General tab holds the harness's lists.
  fireEvent.click((await screen.findAllByRole("button", { name: /^Edit/ }))[0]!);
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(await within(dialog).findByRole("tab", { name: "General" }));
  return dialog;
}

afterEach(() => {
  cleanup();
  setTransport(null);
});

describe("the bot Settings dialog: Model and Reasoning come from the harness", () => {
  it("lists the harness's models and levels, picks a model from the list, and saves it with bots edit", async () => {
    install();
    openFromDock();
    const model = await screen.findByLabelText("Model");
    await waitFor(() => expect(optionTexts(model)).toContain("Claude Opus (opus)"));
    expect(model.tagName).toBe("SELECT");
    expect(optionTexts(model)).toEqual(["Platform default", "Claude Sonnet (sonnet)", "Claude Opus (opus)", "haiku"]);
    await waitFor(() => expect(optionTexts(screen.getByLabelText("Reasoning"))).toEqual(["Platform default", "minimal", "deep"]));
    expect(calls).toContainEqual(["chat", "models", "claude"]);

    fireEvent.change(model, { target: { value: "opus" } });
    // The levels are read again for the model that was picked.
    await waitFor(() => expect(calls).toContainEqual(["chat", "reasoning", "claude", "--model", "opus"]));
    fireEvent.change(await screen.findByLabelText("Reasoning"), { target: { value: "deep" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.filter((call) => call[1] === "edit")).toHaveLength(1));
    expect(calls.find((call) => call[1] === "edit")).toEqual(["bots", "edit", "--model", "opus", "--reasoning", "deep", "--", "analyst"]);
  });

  it("keeps the model the bot has on the list when the harness no longer names it", async () => {
    install({ models: ok({ harness: "claude", items: [{ id: "opus", name: "opus", is_default: false }], source: "cli" }) });
    openFromDock();
    const model = await screen.findByLabelText("Model");
    await waitFor(() => expect(optionTexts(model)).toContain("opus"));
    expect(model).toHaveValue("sonnet");
    expect(optionTexts(model)).toEqual(["Platform default", "opus", "sonnet"]);
  });

  it("takes a typed model only when the harness's list cannot be read, and says so", async () => {
    install({ models: fail("CONFIG_ERROR", "Harness 'claude' is not installed or detected.") });
    openFromDock();
    const model = await screen.findByLabelText("Model");
    await waitFor(() => expect(model.tagName).toBe("INPUT"));
    expect(screen.getByText(/did not list its models/)).toBeInTheDocument();
    fireEvent.change(model, { target: { value: "my-model" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.find((call) => call[1] === "edit")).toEqual(["bots", "edit", "--model", "my-model", "--", "analyst"]));
  });

  it("shows no Reasoning for a harness that names no level", async () => {
    install({ reasoning: ok({ harness: "claude", model: null, items: [], source: "cli" }) });
    openFromDock();
    await screen.findByLabelText("Model");
    await waitFor(() => expect(calls).toContainEqual(["chat", "reasoning", "claude", "--model", "sonnet"]));
    expect(screen.queryByLabelText("Reasoning")).not.toBeInTheDocument();
  });

  it("is the same dialog, with the same lists, from the dock's gear and from the bot's page", async () => {
    install();
    openFromDock();
    const dockModels = optionTexts(await screen.findByLabelText("Model"));
    await waitFor(() => expect(optionTexts(screen.getByLabelText("Model")).length).toBeGreaterThan(1));
    const fromDock = {
      title: screen.getByRole("heading", { name: /^Bot settings:/ }).textContent,
      tabs: screen.getAllByRole("tab").map((tab) => tab.textContent),
      models: optionTexts(screen.getByLabelText("Model")),
      levels: await waitFor(() => optionTexts(screen.getByLabelText("Reasoning"))),
    };
    expect(dockModels).toBeDefined();
    cleanup();

    const dialog = await openFromPage();
    await within(dialog).findByTestId("config-template");
    await waitFor(() => expect(optionTexts(within(dialog).getByLabelText("Model")).length).toBeGreaterThan(1));
    await waitFor(() => expect(within(dialog).getByLabelText("Reasoning")).toBeInTheDocument());
    const fromPage = {
      title: within(dialog).getByRole("heading", { name: /^Bot settings:/ }).textContent,
      tabs: within(dialog).getAllByRole("tab").map((tab) => tab.textContent),
      models: optionTexts(within(dialog).getByLabelText("Model")),
      levels: optionTexts(within(dialog).getByLabelText("Reasoning")),
    };
    expect(fromPage).toEqual(fromDock);
    expect(fromPage.levels).toEqual(["Platform default", "minimal", "deep"]);
  });
});
