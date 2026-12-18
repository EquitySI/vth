import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { Bots } from "../src/pages/Bots";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOTS_LIST, FIXTURE_DEPARTMENTS_LIST, FIXTURE_FILES_LIST, FIXTURE_MEMORY_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// The agent's page (UX-08j, design agent-page and bot-detail): the tabs Home, Sessions, Schedules, Skills and Settings
// in the address, Settings' providers each with its coloured mark and state and Use, New session with the harness
// picked, and the agents list with each agent's mark.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const harness = (name: string, over: Record<string, unknown> = {}) => ({
  name,
  display_name: name,
  status: "ready",
  detected: true,
  path: `/bin/${name}`,
  version: "1",
  enabled: true,
  default_model: "",
  extra_args: [],
  login_hint: null,
  last_turn: null,
  provider_id: name,
  state: "ready",
  hint: null,
  models: [],
  efforts: [],
  color: `harness.${name}`,
  ...over,
});
const HARNESSES = [
  harness("claude"),
  harness("codex", { state: "needs-login", hint: "Sign in on this PC: codex login", login_hint: "codex login" }),
  harness("devin"),
  harness("qwen", { status: "not_detected", detected: false, path: null, state: "not-installed", hint: "Not found on this computer: install qwen, then run vth chat harnesses list." }),
];

const seen: string[][] = [];
const callsOf = (...prefix: string[]) => seen.filter((argv) => starts(argv, ...prefix));

function transport(answer: (argv: string[]) => Envelope | undefined = () => undefined): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      const own = answer(argv);
      if (own) return own;
      if (starts(argv, "bots", "show")) return ok({ ...FIXTURE_BOT_ANALYST, harness: { name: "claude", model: null, reasoning: null } });
      if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
      if (starts(argv, "departments", "list")) return ok(FIXTURE_DEPARTMENTS_LIST);
      if (starts(argv, "chat", "harnesses")) return ok({ items: HARNESSES });
      if (starts(argv, "chat", "sessions", "new")) return ok({ id: "s_new", title: "New chat", harness: "devin", model: "", bot_id: "analyst" });
      if (starts(argv, "chat", "sessions", "list")) return ok({ items: [], total: 0 });
      if (starts(argv, "bots", "schedules", "board")) return ok(FIXTURE_SCHEDULES_BOARD);
      if (starts(argv, "bots", "edit")) return ok(FIXTURE_BOT_ANALYST);
      if (starts(argv, "bots", "skills", "list")) return ok({ bot_id: "analyst", items: [], hidden: [] });
      if (starts(argv, "bots", "shared-skills", "list")) return ok({ items: [], total: 0 });
      if (starts(argv, "bots", "memory", "list")) return ok(FIXTURE_MEMORY_LIST);
      if (starts(argv, "bots", "files", "list")) return ok(FIXTURE_FILES_LIST);
      if (starts(argv, "bots", "profile", "show")) return ok({ bot: "analyst", template: null, files: {}, skills: [] });
      return ok({});
    },
    stream() {
      throw new Error("no stream");
    },
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{`${location.pathname}${location.search}`}</span>;
}

function show(at: string, answer?: (argv: string[]) => Envelope | undefined) {
  setTransport(transport(answer));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={[at]}>
          <Routes>
            <Route path="/agents" element={<Bots />} />
            <Route path="/agents/:id" element={<BotWorkspace />} />
            <Route path="*" element={<span>elsewhere</span>} />
          </Routes>
          <Where />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

const tabs = () => screen.findByRole("tablist", { name: "Agent" });

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
});

describe("the agent's page", () => {
  it("has Home, Sessions, Schedules, Skills and Settings, each in the address", async () => {
    show("/agents/analyst");
    const strip = await tabs();
    expect(within(strip).getAllByRole("tab").map((tab) => tab.textContent?.replace(/\d+$/, "").trim())).toEqual(["Home", "Sessions", "Schedules", "Skills", "Settings"]);
    fireEvent.click(within(strip).getByRole("tab", { name: /Schedules/ }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=schedules"));
    expect(await screen.findByRole("button", { name: "All schedules" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "All schedules" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/schedules"));
  });

  it("draws the agent's harness as its coloured mark", async () => {
    show("/agents/analyst");
    await tabs();
    expect(screen.getByRole("img", { name: "Answers with claude" })).toHaveAttribute("data-harness", "claude");
  });

  it("settings-providers: each provider with its mark, Ready, Needs login or Not available, and its hint", async () => {
    show("/agents/analyst?tab=settings");
    const list = await screen.findByRole("list", { name: "Harnesses" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((item) => item.querySelector("[data-harness]")?.getAttribute("data-harness"))).toEqual(["claude", "codex", "devin", "qwen"]);
    expect(within(rows[0] as HTMLElement).getByText("Its harness")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText("Needs login")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText("Sign in on this PC: codex login")).toBeInTheDocument();
    expect(within(rows[3] as HTMLElement).getByText("Not available")).toBeInTheDocument();
    expect(within(rows[3] as HTMLElement).queryByRole("button", { name: /Use/ })).toBeNull();
    fireEvent.click(within(rows[2] as HTMLElement).getByRole("button", { name: /Use/ }));
    await waitFor(() => expect(callsOf("bots", "edit")).toHaveLength(1));
    expect(callsOf("bots", "edit")[0]).toEqual(expect.arrayContaining(["--harness", "devin", "analyst"]));
  });

  it("settings: a refused Use says why", async () => {
    show("/agents/analyst?tab=settings", (argv) => (starts(argv, "bots", "edit") ? fail("BOT_FORBIDDEN", "This bot is managed elsewhere.") : undefined));
    const list = await screen.findByRole("list", { name: "Harnesses" });
    fireEvent.click(within(list).getByRole("button", { name: /Use/ }));
    expect(await screen.findByText("The harness was not changed")).toBeInTheDocument();
    expect(screen.getByText("This bot is managed elsewhere.")).toBeInTheDocument();
  });

  it("settings' Advanced parts keep the Settings tab and their own address", async () => {
    show("/agents/analyst?tab=memory");
    const strip = await tabs();
    expect(within(strip).getByRole("tab", { name: "Settings" })).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("radio", { name: "Files" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=files"));
    fireEvent.click(screen.getByRole("radio", { name: "General" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/agents/analyst?tab=settings"));
  });

  it("sessions: New session lists the providers and starts one with the harness picked", async () => {
    show("/agents/analyst?tab=sessions");
    fireEvent.click(await screen.findByRole("button", { name: "New session" }));
    const devin = await screen.findByRole("menuitem", { name: /devin/ });
    expect(screen.getByRole("menuitem", { name: /codex/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(devin);
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/chat?session=s_new"));
    expect(callsOf("chat", "sessions", "new")[0]).toEqual(["chat", "sessions", "new", "--bot", "analyst", "--harness", "devin"]);
  });
});

describe("the agents list", () => {
  it("draws each agent's harness as its coloured mark", async () => {
    show("/agents");
    await screen.findByText("Analyst");
    expect(document.querySelectorAll("[data-harness]").length).toBeGreaterThan(0);
  });
});
