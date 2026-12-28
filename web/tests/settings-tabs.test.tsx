import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetInstall } from "../src/api/settings";
import { type Envelope, setTransport } from "../src/api/transport";
import { UPDATE_KEY } from "../src/screens/settings/updateCheck";
import { pickValue } from "../src/design/primitives/testing";
import { I18nBridge } from "../src/i18n";
import { I18nProvider } from "../src/lib/i18n";
import { Settings } from "../src/pages/Settings";
import { Renamed } from "../src/routes/redirects";
import { modelOptions, readSettingsAddress, turnText, writeSettingsAddress } from "../src/screens/settings/settings";
import manifest from "../../vector_trading/examples/manifest.json";
import { HARNESSES, MODELS } from "./fixtures/harnesses";
import { missing, textsOf } from "./i18n-words";

// The tabs of Settings (General, Theme, Language, Harnesses, Examples) and the harness table (Spec 16 row 27, Spec 29 section 3),
// on a fake PC: the address of each tab, the old Data tab that lands on the Storage panel, a harness turned on or off or
// given a default model, a refused change, an open row with its commands to copy, and the Vietnamese of every text.

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });

/** `fund` of `examples status` before the first setup. */
const NO_FUND = {
  phase: "not_set_up", job: null, items: [], total: 15, busy: false, finished_at: null,
  steps: manifest.steps.map((label, at) => ({ index: at + 1, label, state: "waiting", reason: null, error: null })),
};

interface Pc {
  sent: string[][];
  harnesses: typeof HARNESSES;
  /** `chat harnesses set` answers this when set. */
  refuse: Envelope | null;
  /** `chat harnesses set` waits this long. */
  delay: number;
  /** `chat models` fails for every harness. */
  noModels: boolean;
}

function install(partial: Partial<Pc> = {}): Pc {
  const state: Pc = { sent: [], harnesses: HARNESSES, refuse: null, delay: 0, noModels: false, ...partial };
  setTransport({
    async run(argv) {
      state.sent.push(argv);
      if (argv[0] === "version") return ok({ version: "0.3.0", engine: "0.3.0", python: "3.12.3" });
      if (argv.join(" ") === "chat harnesses") return ok({ items: state.harnesses });
      if (argv[0] === "chat" && argv[1] === "models") {
        if (state.noModels) return fail("HARNESS_ERROR", "the harness did not answer");
        return ok({ harness: argv[2], source: "cache", items: (MODELS[argv[2] ?? ""] ?? []).map((id) => ({ id, name: id, is_default: false })) });
      }
      if (argv.slice(0, 3).join(" ") === "chat harnesses set") {
        if (state.delay > 0) await new Promise((done) => setTimeout(done, state.delay));
        if (state.refuse) return state.refuse;
        const row = state.harnesses.find((item) => item.name === argv[3]);
        if (!row) return fail("NOT_FOUND", "no such harness");
        const model = argv.indexOf("--model");
        const next = {
          ...row,
          ...(model > 0 ? { default_model: argv[model + 1] ?? "" } : {}),
          ...(argv.includes("--enable") ? { enabled: true } : argv.includes("--disable") ? { enabled: false } : {}),
        };
        state.harnesses = state.harnesses.map((item) => (item.name === row.name ? next : item));
        return ok(next);
      }
      if (argv.join(" ") === "examples status") return ok({ generated: false, fund: NO_FUND });
      if (argv.join(" ") === "examples list") {
        return ok({ ...manifest, datasets: ["example_sim"], runs: manifest.runs.map((row) => row.id), accounts: manifest.accounts.map((row) => ({ ...row, fields: [], command: null })) });
      }
      return fail("UNEXPECTED", argv.join(" "));
    },
    stream() {
      return { cancel() {}, done: Promise.resolve(fail("UNEXPECTED", "stream")) };
    },
  });
  return state;
}

function Where() {
  const location = useLocation();
  return <output data-testid="where">{`${location.pathname}${location.search}`}</output>;
}

async function pass(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function open(at: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(UPDATE_KEY, { current: "0.3.0", latest: "0.3.0", available: false, notes: "", published: null, url: null, mode: "pip_wheel" });
  render(
    <I18nProvider>
      <I18nBridge>
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={[at]}>
            <Routes>
              <Route path="/settings" element={<Renamed page={<Settings />} />} />
              <Route path="*" element={null} />
            </Routes>
            <Where />
          </MemoryRouter>
        </QueryClientProvider>
      </I18nBridge>
    </I18nProvider>,
  );
  await pass(50);
}

const where = () => screen.getByTestId("where").textContent;
const tab = (name: string) => fireEvent.click(screen.getByRole("tab", { name }));
const rowOf = (name: string) => screen.getAllByRole("row").find((row) => within(row).queryByText(name, { exact: true })) as HTMLElement;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-06T10:00:00Z"));
  resetInstall();
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  setTransport(null);
  vi.useRealTimers();
});

describe("the address", () => {
  it("reads the tab, opens Harnesses for a harness named alone, and writes only what is not the default", () => {
    expect(readSettingsAddress(new URLSearchParams(""))).toEqual({ tab: "general", harness: null });
    expect(readSettingsAddress(new URLSearchParams("tab=theme"))).toEqual({ tab: "theme", harness: null });
    expect(readSettingsAddress(new URLSearchParams("tab=nope"))).toEqual({ tab: "general", harness: null });
    expect(readSettingsAddress(new URLSearchParams("harness=codex"))).toEqual({ tab: "harnesses", harness: "codex" });
    expect(writeSettingsAddress({ tab: "general", harness: null })).toBe("/settings");
    expect(writeSettingsAddress({ tab: "harnesses", harness: "codex" })).toBe("/settings?tab=harnesses&harness=codex");
  });

  it("shows its tabs, General first, and keeps a pressed tab in the address", async () => {
    install();
    await open("/settings");
    expect(screen.getAllByRole("tab").map((item) => item.textContent)).toEqual(["General", "Theme", "Language", "Harnesses", "Examples"]);
    expect(screen.getByRole("tab", { name: "General" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { level: 3, name: "Update the PC" })).toBeInTheDocument();
    tab("Theme");
    await pass(10);
    expect(where()).toBe("/settings?tab=theme");
    expect(screen.getByRole("radiogroup", { name: "Theme" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 3, name: "Update the PC" })).toBeNull();
    tab("Language");
    await pass(10);
    expect(where()).toBe("/settings?tab=language");
    expect(screen.getByText("Saved on this device only.")).toBeInTheDocument();
    tab("General");
    await pass(10);
    expect(where()).toBe("/settings");
  });

  it("reads the example fund only when its tab opens, from a press or from the address", async () => {
    const pc = install();
    await open("/settings");
    expect(pc.sent.some((argv) => argv[0] === "examples")).toBe(false);
    tab("Examples");
    await pass(50);
    expect(where()).toBe("/settings?tab=examples");
    expect(screen.getByRole("heading", { name: "Example fund" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set up full example" })).toBeEnabled();
    cleanup();
    await open("/settings?tab=examples");
    expect(screen.getByRole("tab", { name: "Examples" })).toHaveAttribute("aria-selected", "true");
    expect(pc.sent.filter((argv) => argv[0] === "examples").map((argv) => argv.join(" "))).toEqual(["examples status", "examples list", "examples status", "examples list"]);
  });

  it("has no Data tab: its old addresses land on the Storage panel of the datasets page", async () => {
    install();
    await open("/settings?tab=data");
    expect(where()).toBe("/research/datasets?panel=storage");
    cleanup();
    install();
    await open("/settings?section=data");
    expect(where()).toBe("/research/datasets?panel=storage");
  });
});

describe("the harnesses", () => {
  it("lists every harness with its badge, status, switch, default model, version, command line and last turn", async () => {
    const state = install();
    await open("/settings?tab=harnesses");
    expect(screen.getByRole("heading", { name: "Harnesses" })).toBeInTheDocument();
    expect(within(rowOf("claude")).getByText("Ready")).toBeInTheDocument();
    expect(within(rowOf("codex")).getByText("Disabled")).toBeInTheDocument();
    expect(within(rowOf("grok")).getAllByText("Not found")).toHaveLength(2);
    expect(within(rowOf("claude")).getByRole("switch", { name: "Enable claude" })).toBeChecked();
    expect(within(rowOf("codex")).getByRole("switch", { name: "Enable codex" })).not.toBeChecked();
    expect(within(rowOf("claude")).getByText("Worked 2 min ago")).toBeInTheDocument();
    expect(within(rowOf("codex")).getByText("/opt/codex/bin/codex --sandbox read-only")).toBeInTheDocument();
    // The models are read for the harnesses that are found, never for one that is not.
    expect(state.sent.filter((argv) => argv[1] === "models").map((argv) => argv[2]).sort()).toEqual(["claude", "codex"]);
    expect(screen.getByLabelText("Default model for grok")).toBeDisabled();
  });

  it("turns a harness on with chat harnesses set --enable, and says Saving while it runs", async () => {
    const state = install({ delay: 300 });
    await open("/settings?tab=harnesses");
    fireEvent.click(within(rowOf("codex")).getByRole("switch", { name: "Enable codex" }));
    await pass(10);
    expect(within(rowOf("codex")).getByText("Saving...")).toBeInTheDocument();
    expect(within(rowOf("codex")).getByRole("switch", { name: "Enable codex" })).toBeDisabled();
    // The switch that made the change shows it busy until the PC answers.
    expect(within(rowOf("codex")).getByRole("switch", { name: "Enable codex" })).toHaveAttribute("aria-busy", "true");
    await pass(400);
    expect(within(rowOf("codex")).getByRole("switch", { name: "Enable codex" })).not.toHaveAttribute("aria-busy");
    expect(state.sent.filter((argv) => argv[2] === "set")).toEqual([["chat", "harnesses", "set", "codex", "--enable"]]);
    expect(within(rowOf("codex")).getByText("Ready")).toBeInTheDocument();
  });

  it("sets a default model, and gives the choice back to the harness with an empty one", async () => {
    const state = install();
    await open("/settings?tab=harnesses");
    pickValue("Default model for claude", "sonnet");
    await pass(10);
    pickValue("Default model for claude", "");
    await pass(10);
    expect(state.sent.filter((argv) => argv[2] === "set")).toEqual([
      ["chat", "harnesses", "set", "claude", "--model", "sonnet"],
      ["chat", "harnesses", "set", "claude", "--model", ""],
    ]);
  });

  it("gives a stored default back to the harness when no model list was read, found or not", async () => {
    const grok = { ...HARNESSES[2]!, default_model: "grok-4" };
    const state = install({ noModels: true, harnesses: [HARNESSES[0]!, HARNESSES[1]!, grok] });
    await open("/settings?tab=harnesses");
    // Claude keeps its stored default as the one choice; codex has none and nothing to choose.
    expect(screen.getByLabelText("Default model for claude")).toBeEnabled();
    expect(screen.getByLabelText("Default model for grok")).toBeEnabled();
    expect(screen.getByLabelText("Default model for codex")).toBeDisabled();
    pickValue("Default model for claude", "");
    await pass(10);
    pickValue("Default model for grok", "");
    await pass(10);
    expect(state.sent.filter((argv) => argv[2] === "set")).toEqual([
      ["chat", "harnesses", "set", "claude", "--model", ""],
      ["chat", "harnesses", "set", "grok", "--model", ""],
    ]);
    expect(screen.getByLabelText("Default model for grok")).toBeDisabled();
  });

  it("says a refused change above the table with the PC's message and Dismiss", async () => {
    install({ refuse: fail("CONFIG_ERROR", "the config file is read only") });
    await open("/settings?tab=harnesses");
    fireEvent.click(within(rowOf("claude")).getByRole("switch", { name: "Enable claude" }));
    await pass(10);
    expect(screen.getByText("claude was not changed")).toBeInTheDocument();
    expect(screen.getByText("the config file is read only")).toBeInTheDocument();
    expect(within(rowOf("claude")).getByRole("switch", { name: "Enable claude" })).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("claude was not changed")).toBeNull();
  });

  it("opens a row from the address with its program, arguments, whole last turn and the commands to copy", async () => {
    install();
    const copied = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText: copied }, configurable: true });
    await open("/settings?harness=codex");
    expect(screen.getByRole("tab", { name: "Harnesses" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Failed 3 h ago: Not signed in: run codex login")).toBeInTheDocument();
    expect(screen.getByText("--sandbox read-only")).toBeInTheDocument();
    const command = "vth chat harnesses set codex --path <path> --arg <argument>";
    expect(screen.getByLabelText("Command to set codex")).toHaveTextContent(command);
    fireEvent.click(screen.getByRole("button", { name: /^Copy.*Command to set codex/ }));
    expect(screen.getByRole("button", { name: /^Copied/ })).toBeInTheDocument();
    expect(copied).toHaveBeenCalledWith(command);
    // A press on the open row closes it.
    fireEvent.click(screen.getByRole("button", { name: /codex.*Commands of codex/ }));
    await pass(10);
    expect(where()).toBe("/settings?tab=harnesses");
    // Claude has a sign-in command.
    fireEvent.click(screen.getByRole("button", { name: /claude.*Commands of claude/ }));
    await pass(10);
    expect(where()).toBe("/settings?tab=harnesses&harness=claude");
    expect(screen.getByLabelText("Sign-in command for claude")).toHaveTextContent("claude /login");
  });

  it("keeps a long model name and a long path inside the row", async () => {
    const long = "m".repeat(64);
    install({ harnesses: [{ ...HARNESSES[0]!, default_model: long, path: "/Users/a person/with spaces/bin/claude", extra_args: Array.from({ length: 30 }, (_, i) => `--a${i}`) }] });
    await open("/settings?tab=harnesses&harness=claude");
    expect(modelOptions({ ...HARNESSES[0]!, default_model: long, models: ["opus"], login_hint: null, last_turn: null }).map((option) => option.value)).toEqual(["", long, "opus"]);
    expect(screen.getAllByText(/\/Users\/a person\/with spaces\/bin\/claude/).length).toBeGreaterThan(0);
  });

  it("writes the last turn as a person reads it", () => {
    const now = new Date("2026-12-06T10:00:00Z");
    expect(turnText(null, now)).toBe("No turn yet");
    expect(turnText({ ok: false, at: "2026-12-06T09:00:00Z", code: "AUTH", message: null }, now)).toBe("Failed 1 h ago: AUTH");
  });
});

describe("Vietnamese", () => {
  it("has an entry for every text of the tabs, the harness table, an open row and a refused change", async () => {
    const found = new Set<string>();
    const note = () => textsOf(document.body).forEach((text) => found.add(text));
    install({ refuse: fail("CONFIG_ERROR", "read only") });
    await open("/settings?tab=theme");
    note();
    tab("Language");
    await pass(10);
    note();
    tab("Harnesses");
    await pass(10);
    note();
    fireEvent.click(screen.getByRole("button", { name: /codex.*Commands of codex/ }));
    await pass(10);
    note();
    fireEvent.click(screen.getByRole("button", { name: /claude.*Commands of claude/ }));
    await pass(10);
    fireEvent.click(within(rowOf("claude")).getByRole("switch", { name: "Enable claude" }));
    await pass(10);
    note();
    const own = /^(read only|\/usr\/local\/bin\/claude|\/opt\/codex\/bin\/codex.*|--sandbox read-only|claude|codex|grok|opus|2\.1\.0|0\.9\.1|0\.3\.0|vth 0\.3\.0|Not signed in: run codex login)$/;
    expect(missing([...found].filter((text) => !own.test(text)))).toEqual([]);
  });
});
