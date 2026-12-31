import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { BotInfo } from "../src/api/bots-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider, tintOf } from "../src/design/primitives";
import { MAX_AVATAR_BYTES, base64Bytes, cropBox, cropToPng, sourceProblem } from "../src/design/primitives/avatarimage";
import { Bots } from "../src/pages/Bots";
import { agentsOf, artOf, statusOf, templateOf, writtenTint } from "../src/screens/bots/agentsData";
import { agentsReducer, initialAgentsUi, nameProblem, pageOf } from "../src/screens/bots/agents";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOT_HELPER, FIXTURE_BOT_SCOUT, FIXTURE_DEPARTMENTS_LIST, FIXTURE_FATHER } from "./fixtures/bots";

// The Agents list (UX11-34, design agents and agent-create, PC): the table with Status (Idle, Replying, Paused, Off),
// Harness, Last session and Sessions; the toolbar's search, filters, sort, View switches and the selection bar; the row
// menu; and New agent: From a template or Blank, a search, the avatar, a name another agent has said before anything is
// sent, and Ctrl+Enter. Every call is a `vth` command through the transport.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const BOTS: BotInfo[] = [
  { ...FIXTURE_FATHER, replying: false, paused: false, last_spoke_at: null },
  { ...FIXTURE_BOT_ANALYST, replying: true, paused: false, last_spoke_at: "2026-11-23T01:30:00Z", template: "quant-researcher" },
  { ...FIXTURE_BOT_SCOUT, replying: false, paused: true, last_spoke_at: null },
  { ...FIXTURE_BOT_HELPER, replying: false, paused: false, last_spoke_at: null },
];

const session = (id: string, bot: string, title: string, at: string) => ({
  id,
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  conversation_id: null,
  title,
  created_at: at,
  updated_at: at,
  message_count: 2,
  bot_id: bot,
  schedule_id: null,
  home: false,
  home_until: null,
});
const SESSIONS = [session("s2", "analyst", "Morning check", "2026-11-23T01:30:00Z"), session("s1", "analyst", "Older note", "2026-11-22T01:30:00Z"), session("s3", "scout", "Scan", "2026-11-21T01:30:00Z")];

const template = (id: string, role: string, over: Record<string, unknown> = {}) => ({
  id,
  version: 1,
  name: `${role} agent`,
  description: `Does the ${role} work.`,
  skills: ["query-data", "explain-run"],
  role,
  department: "research",
  harness: "claude",
  model: "Opus 5.5",
  head: false,
  reach: ["data"],
  avatar: { style: 2, tint: 1 },
  available: true,
  reason: null,
  ...over,
});
const TEMPLATES = [template("cio", "CIO", { head: true, department: "investment" }), template("quant-researcher", "Quant Researcher"), template("compliance", "Compliance", { available: false, reason: "Needs the audit file." })];

const harness = (name: string, over: Record<string, unknown> = {}) => ({
  name,
  display_name: name === "claude" ? "Claude" : "Codex",
  status: "ready",
  detected: true,
  path: `/bin/${name}`,
  version: "1",
  enabled: true,
  default_model: "",
  extra_args: [],
  provider_id: name,
  state: "ready",
  hint: null,
  models: name === "claude" ? [{ id: "claude-opus-5-5", name: "Opus 5.5", is_default: false }, { id: "claude-sonnet-5-5", name: "Sonnet 5.5", is_default: true }] : [],
  efforts: [],
  ...over,
});
const HARNESSES = [harness("claude"), harness("codex", { status: "not_detected", detected: false, state: "not-installed", hint: "Not found on this computer." })];

// A 1x1 PNG.
const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

const seen: { argv: string[]; stdin?: string | undefined }[] = [];
const callsOf = (...prefix: string[]) => seen.filter((call) => starts(call.argv, ...prefix));

function transport(answer: (argv: string[]) => Envelope | undefined = () => undefined): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      const own = answer(argv);
      if (own) return own;
      if (starts(argv, "bots", "list")) return ok({ items: BOTS, total: BOTS.length });
      if (starts(argv, "departments", "list")) return ok(FIXTURE_DEPARTMENTS_LIST);
      if (starts(argv, "chat", "sessions", "list")) return ok({ items: SESSIONS, total: SESSIONS.length });
      if (starts(argv, "chat", "sessions", "new")) return ok({ ...session("s_new", "analyst", "New", "2026-11-24T00:00:00Z") });
      if (starts(argv, "chat", "sessions", "renew")) return ok({ old: {}, home: {} });
      if (starts(argv, "chat", "harnesses")) return ok({ items: HARNESSES });
      if (starts(argv, "bots", "templates", "list")) return ok({ items: TEMPLATES, total: TEMPLATES.length });
      if (starts(argv, "bots", "avatar")) {
        const id = argv.at(-1) ?? "";
        if (id === "analyst") {
          const picture = { mime: "image/png", bytes: 68, sha256: "abc", path: ".vt/avatar.png", ...(argv.includes("--read") ? { base64: PNG } : {}) };
          return ok({ bot_id: id, style: 3, tint: 2, picture });
        }
        return ok({ bot_id: id, style: 1, tint: null, picture: null });
      }
      if (starts(argv, "bots", "create")) {
        const name = argv[argv.indexOf("--name") + 1] ?? "Agent";
        return ok({ ...FIXTURE_BOT_HELPER, id: name.toLowerCase(), name, enabled: true });
      }
      if (starts(argv, "bots", "disable") || starts(argv, "bots", "enable")) return ok({ ...FIXTURE_BOT_SCOUT, enabled: argv[1] === "enable" });
      return ok({});
    },
    stream() {
      throw new Error("no stream");
    },
  };
}

function Probe() {
  const location = useLocation();
  return <span data-testid="location">{`${location.pathname}${location.search}`}</span>;
}

function renderList(initial = "/agents", answer?: (argv: string[]) => Envelope | undefined) {
  setTransport(transport(answer));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={[initial]}>
          <Bots />
          <Probe />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

const table = () => screen.findByRole("table", { name: "Agents" });
const rowOf = async (name: string) => (await screen.findByRole("button", { name: `Open ${name}` })).closest("tr") as HTMLElement;
const location = () => screen.getByTestId("location").textContent;

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
  vi.restoreAllMocks();
});

describe("the Agents table", () => {
  it("lists every agent with its status, harness, last session and sessions, and counts the replying ones", async () => {
    renderList();
    await table();
    expect(screen.getByRole("heading", { name: "Agents", level: 1 })).toBeInTheDocument();
    expect(await screen.findByText("4 agents in 1 department, 1 replying")).toBeInTheDocument();
    expect(within(await rowOf("Analyst")).getByText("Replying")).toBeInTheDocument();
    expect(within(await rowOf("Scout")).getByText("Paused")).toBeInTheDocument();
    expect(within(await rowOf("Helper")).getByText("Off")).toBeInTheDocument();
    expect(within(await rowOf("Father")).getByText("Idle")).toBeInTheDocument();
    const analyst = await rowOf("Analyst");
    expect(within(analyst).getByText("Morning check")).toBeInTheDocument();
    expect(within(analyst).getByText("2")).toBeInTheDocument();
    expect(within(analyst).getByText("sonnet")).toBeInTheDocument();
    expect(within(await rowOf("Father")).getByText("Chat default")).toBeInTheDocument();
    expect(screen.getByText("Analyst replying now.")).toBeInTheDocument();
  });

  it("draws the picture the PC keeps, read with --read only while its digest is new, and the mark of the others", async () => {
    renderList();
    const analyst = await rowOf("Analyst");
    await waitFor(() => expect(analyst.querySelector("img")?.getAttribute("src")).toBe(`data:image/png;base64,${PNG}`));
    // The digest is kept for the page's life: an earlier test may have read this picture already.
    expect(callsOf("bots", "avatar", "--read").length).toBeLessThanOrEqual(1);
    expect((await rowOf("Scout")).querySelector("img")).toBeNull();
  });

  it("filters by status and harness, hides off and paused agents, searches, and clears", async () => {
    renderList();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: "Paused" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open Analyst" })).toBeNull());
    expect(screen.getByRole("button", { name: "Open Scout" })).toBeInTheDocument();
    expect(screen.getByText("1 of 4")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Clear filters" })[0]!);
    expect(await screen.findByRole("button", { name: "Open Analyst" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View" }));
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: /Hide off agents/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open Helper" })).toBeNull());
    fireEvent.click(screen.getByRole("button", { name: "View" }));
    fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: /Hide paused agents/ }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open Scout" })).toBeNull());

    fireEvent.change(screen.getByRole("searchbox", { name: "Search agents" }), { target: { value: "nothing like it" } });
    expect(await screen.findByText("No agent matches")).toBeInTheDocument();
  });

  it("turns the picked agents off from the selection bar, one `bots disable` each, and reads the list again", async () => {
    renderList();
    await table();
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Analyst" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Helper" }));
    const bar = await screen.findByRole("toolbar", { name: "Selected rows" });
    expect(within(bar).getByText("2 selected")).toBeInTheDocument();
    const before = callsOf("bots", "list").length;
    fireEvent.click(within(bar).getByRole("button", { name: "Turn off" }));
    // Helper is off already: only Analyst is sent.
    await waitFor(() => expect(callsOf("bots", "disable")).toHaveLength(1));
    expect(callsOf("bots", "disable")[0]?.argv).toEqual(["bots", "disable", "--", "analyst"]);
    await waitFor(() => expect(callsOf("bots", "list").length).toBeGreaterThan(before));
    expect(screen.queryByRole("toolbar", { name: "Selected rows" })).toBeNull();
  });

  it("row menu: Edit opens Settings, Turn on sends `bots enable`, New session starts one with the harness picked", async () => {
    renderList();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of helper" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Turn on/ }));
    await waitFor(() => expect(callsOf("bots", "enable")).toHaveLength(1));

    fireEvent.click(screen.getByRole("button", { name: "Actions of analyst" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New session/ }));
    const dialog = await screen.findByRole("dialog", { name: "New session with Analyst" });
    fireEvent.click(within(dialog).getByRole("menuitem", { name: /Claude/ }));
    await waitFor(() => expect(location()).toBe("/chat?session=s_new"));
    expect(callsOf("chat", "sessions", "new")[0]?.argv).toEqual(expect.arrayContaining(["--bot", "analyst", "--harness", "claude"]));
  });

  it("row menu: Edit goes to the agent's Settings tab", async () => {
    renderList();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of scout" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /^Edit/ }));
    expect(location()).toBe("/agents/scout?tab=settings");
  });

  it("renews an agent's Home from New session, after asking", async () => {
    renderList();
    await table();
    fireEvent.click(screen.getByRole("button", { name: "Actions of analyst" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /New session/ }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "New session with Analyst" })).getByRole("menuitem", { name: /Renew Home session/ }));
    const ask = await screen.findByRole("dialog", { name: "Renew the Home session of Analyst?" });
    expect(callsOf("chat", "sessions", "renew")).toHaveLength(0);
    fireEvent.click(within(ask).getByRole("button", { name: "Renew Home" }));
    await waitFor(() => expect(callsOf("chat", "sessions", "renew")[0]?.argv).toEqual(["chat", "sessions", "renew", "--bot", "analyst"]));
    expect(await screen.findByText("Home renewed")).toBeInTheDocument();
  });

  it("says the list did not load, with Try again", async () => {
    let failing = true;
    renderList("/agents", (argv) => (starts(argv, "bots", "list") && failing ? fail("INTERNAL", "The bot store is locked.") : undefined));
    expect(await screen.findByText("The agents did not load")).toBeInTheDocument();
    failing = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: "Open Analyst" })).toBeInTheDocument();
  });
});

describe("New agent", () => {
  const openNew = async () => {
    await table();
    fireEvent.click(screen.getByRole("button", { name: "New agent" }));
    return screen.findByRole("dialog", { name: "New agent" });
  };

  it("lists the roles that can be hired, narrows them with the search, and fills the form from the one picked", async () => {
    renderList();
    const dialog = await openNew();
    expect(await within(dialog).findByRole("radio", { name: /CIO/ })).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio", { name: /Compliance/ })).toBeNull();
    fireEvent.change(within(dialog).getByRole("textbox", { name: "Search roles" }), { target: { value: "quant" } });
    await waitFor(() => expect(within(dialog).queryByRole("radio", { name: /CIO/ })).toBeNull());
    fireEvent.click(within(dialog).getByRole("radio", { name: /Quant Researcher/ }));
    expect(await within(dialog).findByRole("textbox", { name: "Name" })).toHaveValue("Quant Researcher");
    expect(within(dialog).getByRole("textbox", { name: "What it does" })).toHaveValue("Does the Quant Researcher work.");
  });

  it("the form has the avatar with its pencil and the harness with its mark", async () => {
    renderList();
    const dialog = await openNew();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Blank" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue" }));
    await within(dialog).findByRole("textbox", { name: "Name" });
    expect(within(dialog).getByRole("button", { name: /^Change the avatar/ })).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: /Harness/ }));
    await waitFor(() => expect(document.querySelectorAll("[role=menu] [data-harness], [role=listbox] [data-harness]").length).toBeGreaterThan(0));
  });

  it("says a name another agent has before anything is sent, and an empty one once Create is tried", async () => {
    renderList();
    const dialog = await openNew();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Blank" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue" }));
    const name = await within(dialog).findByRole("textbox", { name: "Name" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText("Give it a name.")).toBeInTheDocument();
    fireEvent.change(name, { target: { value: "analyst" } });
    expect(await within(dialog).findByText("An agent with this name already exists. Pick another name.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(callsOf("bots", "create")).toHaveLength(0);
  });

  it("creates a blank agent with Ctrl+Enter: `bots create` with no id, then its mark, then its page", async () => {
    renderList();
    const dialog = await openNew();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Blank" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue" }));
    fireEvent.change(await within(dialog).findByRole("textbox", { name: "Name" }), { target: { value: "Nova" } });
    fireEvent.change(within(dialog).getByRole("textbox", { name: "What it does" }), { target: { value: "Watches fees." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Change the avatar of Nova" }));
    fireEvent.click(within(dialog).getByRole("radio", { name: "Bars" }));
    fireEvent.click(within(dialog).getByRole("radio", { name: "Tint 3" }));
    fireEvent.keyDown(within(dialog).getByRole("textbox", { name: "Name" }), { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(location()).toBe("/agents/nova?created=1"));
    expect(callsOf("bots", "create")).toHaveLength(1);
    expect(callsOf("bots", "create")[0]?.argv).toEqual(["bots", "create", "--name", "Nova", "--description", "Watches fees."]);
    expect(callsOf("bots", "avatar", "--style")[0]?.argv).toEqual(["bots", "avatar", "--style", "2", "--tint", "2", "--", "nova"]);
  });

  it("draws a colour of one's own, and creates an agent with one", async () => {
    renderList("/agents", (argv) => (starts(argv, "bots", "avatar") && argv.at(-1) === "scout" ? ok({ bot_id: "scout", style: 1, tint: null, custom: "#2f6f9f", picture: null }) : undefined));
    await screen.findAllByText("Scout");
    await waitFor(() => expect(document.querySelector<HTMLElement>("[data-custom]")).toHaveStyle({ background: "#2f6f9f" }));
    expect(document.querySelectorAll("[data-custom]")).toHaveLength(1);
    const dialog = await openNew();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Blank" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue" }));
    fireEvent.change(await within(dialog).findByRole("textbox", { name: "Name" }), { target: { value: "Nova" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Change the avatar of Nova" }));
    fireEvent.change(document.querySelector("input[type=color]")!, { target: { value: "#804020" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(callsOf("bots", "avatar", "--style")).toHaveLength(1));
    expect(callsOf("bots", "avatar", "--style")[0]?.argv).toEqual(["bots", "avatar", "--style", "0", "--custom", "#804020", "--", "nova"]);
  });

  it("takes only a colour as #rrggbb, and writes the name's tint where another colour is left", () => {
    expect(artOf("Nova", { style: 1, tint: null, custom: "#2F6f9f" }).custom).toBe("#2F6f9f");
    for (const custom of ["red", "#fff", "url(https://example.com/x.png)", "#2f6f9f;color:red", null, undefined]) {
      expect(artOf("Nova", { style: 1, tint: 4, custom })).toMatchObject({ tint: 4, custom: null });
    }
    const plain = artOf("Nova", { style: 1, tint: null });
    expect(writtenTint(plain, null)).toBeNull();
    expect(writtenTint(plain, { tint: null, custom: null })).toBeNull();
    expect(writtenTint(plain, { tint: 5 })).toBe(tintOf("Nova"));
    expect(writtenTint(plain, { tint: null, custom: "#2f6f9f" })).toBe(tintOf("Nova"));
    expect(writtenTint({ ...plain, custom: "#2f6f9f" }, { tint: 5 })).toBeNull();
    expect(writtenTint({ ...plain, tint: 1 }, { tint: 5 })).toBe(1);
  });

  it("creates from a template with its harness and the model the picker names", async () => {
    renderList();
    const dialog = await openNew();
    fireEvent.click(await within(dialog).findByRole("radio", { name: /CIO/ }));
    await within(dialog).findByRole("textbox", { name: "Name" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    await waitFor(() => expect(callsOf("bots", "create")).toHaveLength(1));
    expect(callsOf("bots", "create")[0]?.argv).toEqual(["bots", "create", "--template", "cio", "--name", "CIO", "--description", "Does the CIO work.", "--harness", "claude", "--model", "claude-opus-5-5"]);
  });

  it("shows what `bots create` refused and keeps the form, with Try again", async () => {
    renderList("/agents", (argv) => (starts(argv, "bots", "create") ? fail("BOT_INVALID", "invalid bot name: use 1 to 64 characters after trimming") : undefined));
    const dialog = await openNew();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Blank" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue" }));
    fireEvent.change(await within(dialog).findByRole("textbox", { name: "Name" }), { target: { value: "Nova" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await within(dialog).findByText("invalid bot name: use 1 to 64 characters after trimming")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: "Name" })).toHaveValue("Nova");
  });

  it("refuses a file that is not a picture in the avatar choices, in words", async () => {
    renderList();
    const dialog = await openNew();
    fireEvent.click(within(dialog).getByRole("radio", { name: "Blank" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Continue" }));
    fireEvent.click(await within(dialog).findByRole("button", { name: "Change the avatar of this agent" }));
    const file = new File(["%PDF"], "notes.pdf", { type: "application/pdf" });
    fireEvent.change(within(dialog).getByLabelText("Picture file"), { target: { files: [file] } });
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("That file is not an image. Pick a PNG, a JPG or an SVG.");
  });

  it("opens from /agents?new=1 once the list has loaded", async () => {
    renderList("/agents?new=1");
    expect(await screen.findByRole("dialog", { name: "New agent" })).toBeInTheDocument();
  });
});

describe("the list as data", () => {
  it("says one word per agent: off, then replying, then paused, else idle", () => {
    expect(statusOf({ enabled: false, replying: true, paused: true })).toBe("off");
    expect(statusOf({ enabled: true, replying: true, paused: true })).toBe("replying");
    expect(statusOf({ enabled: true, replying: false, paused: true })).toBe("paused");
    expect(statusOf({ enabled: true })).toBe("idle");
  });

  it("orders the chief, then each department's members, and counts each agent's sessions", () => {
    const view = agentsOf({ bots: BOTS, departments: FIXTURE_DEPARTMENTS_LIST.items, sessions: SESSIONS, templates: TEMPLATES, faces: new Map() });
    expect(view.items.map((agent) => agent.id)).toEqual(["father", "analyst", "scout", "helper"]);
    expect(view.items.map((agent) => agent.sessions)).toEqual([0, 2, 1, 0]);
    expect(view.items[1]).toMatchObject({ role: "Quant Researcher", lead: "Father", status: "replying" });
    expect(view.items[2]).toMatchObject({ lead: "Analyst" });
  });

  it("sorts and filters with the reducer, the chief first in the manual order", () => {
    const view = agentsOf({ bots: BOTS, departments: FIXTURE_DEPARTMENTS_LIST.items, sessions: SESSIONS, templates: TEMPLATES, faces: new Map() });
    const byName = agentsReducer(initialAgentsUi, { type: "sort", key: "name" });
    expect(pageOf(view, byName).rows.map((agent) => agent.name)).toEqual(["Analyst", "Father", "Helper", "Scout"]);
    const flipped = agentsReducer(byName, { type: "sort", key: "name" });
    expect(flipped.sort.asc).toBe(false);
    const claude = agentsReducer(initialAgentsUi, { type: "harness", values: ["claude"] });
    expect(pageOf(view, claude).rows.map((agent) => agent.id)).toEqual(["analyst", "scout"]);
  });

  it("marks a template that is not available, with its reason", () => {
    expect(templateOf(TEMPLATES[2]!)).toMatchObject({ name: "Compliance", available: false, reason: "Needs the audit file." });
  });

  it("keeps the harness of a template whatever its name is, and shows the name the PC has for it", () => {
    expect(templateOf(template("x", "X", { harness: "demo-harness" }))).toMatchObject({ harness: "demo-harness", available: true, reason: null });
    expect(templateOf(template("x", "X", { harness: "demo-harness" }), () => "Demo harness")).toMatchObject({ harness: "demo-harness", harness_name: "Demo harness" });
    expect(templateOf(template("x", "X", { harness: null }))).toMatchObject({ harness: "", available: true });
  });

  it("checks a name: empty, taken (any case) and too long", () => {
    expect(nameProblem("  ", [])).toBe("Give it a name.");
    expect(nameProblem("ANALYST", ["Analyst"])).toMatch(/already exists/);
    expect(nameProblem("x".repeat(65), [])).toMatch(/64 characters/);
    expect(nameProblem("Nova", ["Analyst"])).toBeNull();
  });
});

describe("the picture cropped in the browser", () => {
  it("keeps a square of the short side over the zoom, moved by the centre", () => {
    expect(cropBox(400, 200, { zoom: 1, x: 0, y: 0 })).toEqual({ sx: 100, sy: 0, side: 200 });
    expect(cropBox(400, 200, { zoom: 2, x: -1, y: 1 })).toEqual({ sx: 0, sy: 100, side: 100 });
    // Out of range is held at the edges.
    expect(cropBox(400, 200, { zoom: 9, x: 5, y: 0 })).toEqual(cropBox(400, 200, { zoom: 3, x: 1, y: 0 }));
  });

  it("draws the PNG at the largest side within 256 KiB, smaller when it is over", () => {
    const sides: number[] = [];
    const big = "A".repeat(Math.ceil(((MAX_AVATAR_BYTES + 10) * 4) / 3));
    const png = cropToPng({ width: 1000, height: 1000 }, { zoom: 1, x: 0, y: 0 }, (_box, side) => {
      sides.push(side);
      return `data:image/png;base64,${side > 192 ? big : "AAAA"}`;
    });
    expect(sides).toEqual([256, 192]);
    expect(png).toBe("data:image/png;base64,AAAA");
    expect(cropToPng({ width: 10, height: 10 }, { zoom: 1, x: 0, y: 0 }, () => "")).toBeNull();
    expect(base64Bytes("AAAA")).toBe(3);
  });

  it("reads PNG, JPEG, SVG, WebP and GIF of at most 2 MB", () => {
    expect(sourceProblem({ type: "image/png", size: 1000 })).toBeNull();
    expect(sourceProblem({ type: "image/svg+xml", size: 1000 })).toBeNull();
    expect(sourceProblem({ type: "application/pdf", size: 1000 })).toMatch(/not an image/);
    expect(sourceProblem({ type: "image/jpeg", size: 2 * 1024 * 1024 })).toBeNull();
    expect(sourceProblem({ type: "image/jpeg", size: 2 * 1024 * 1024 + 1 })).toMatch(/over 2 MB/);
  });
});
