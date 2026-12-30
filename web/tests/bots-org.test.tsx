import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockSession } from "../src/api/dock-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { translate } from "../src/i18n/translate";
import { DeviceProvider } from "../src/design/primitives";
import { Bots } from "../src/pages/Bots";
import { Chat } from "../src/pages/Chat";
import {
  FIXTURE_BOT_HELPER,
  FIXTURE_BOTS_LIST,
  FIXTURE_DEPARTMENTS_LIST,
} from "./fixtures/bots";

// The Agents page's own changes on the PC (Spec 31 sections 7.3, 7.4 and 10.3, kept by UX11-34): delete an agent from its
// row menu, and make, rename and remove a department from the grouped table; the list read again on a timer; and the
// phone's grouped list, which creates nothing. The table, its filters and New agent are in agents-list.test.tsx.

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const SESSION: DockSession = {
  id: "s_analyst_1",
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  conversation_id: null,
  title: "Morning check",
  created_at: "2026-11-23T01:00:00Z",
  updated_at: "2026-11-23T01:30:00Z",
  message_count: 4,
  bot_id: "analyst",
  schedule_id: null,
  home: true,
  home_until: null,
};

const TEMPLATES = [
  { id: "quant-researcher", version: 1, name: "Quant Researcher", description: "Writes and tests alphas.", skills: ["alpha-ideas"] },
  { id: "ops-watch", version: 1, name: "Ops Watch", description: "Watches the live accounts.", skills: [] },
];
const HARNESSES = [
  { name: "claude", display_name: "Claude", status: "ready", detected: true, path: null, version: null, enabled: true, default_model: "", extra_args: [] },
  { name: "codex", display_name: "Codex", status: "not_detected", detected: false, path: null, version: null, enabled: true, default_model: "", extra_args: [] },
];

const seen: { argv: string[]; stdin?: string | undefined }[] = [];
const callsOf = (...prefix: string[]) => seen.filter((call) => starts(call.argv, ...prefix)).map((call) => call.argv);

interface Options {
  bots?: unknown;
  departments?: unknown;
  /** Answers a call itself; return undefined to fall through to the fixtures. */
  answer?: (argv: string[]) => Envelope | Promise<Envelope> | undefined;
}

function transport(options: Options): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      const own = options.answer?.(argv);
      if (own !== undefined) return own;
      if (starts(argv, "bots", "list")) return ok(options.bots ?? FIXTURE_BOTS_LIST);
      if (starts(argv, "departments", "list")) return ok(options.departments ?? FIXTURE_DEPARTMENTS_LIST);
      if (starts(argv, "chat", "sessions", "list")) return ok({ items: [SESSION], total: 1 });
      if (starts(argv, "bots", "templates", "list")) return ok({ items: TEMPLATES, total: 2 });
      if (starts(argv, "chat", "harnesses")) return ok({ items: HARNESSES });
      if (starts(argv, "bots", "avatar")) return ok({ bot_id: argv.at(-1), style: 1, tint: null, picture: null });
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

function renderBots(initial = "/agents", options: Options = {}, platform: "pc" | "app" = "pc") {
  setTransport(transport(options));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  render(
    <QueryClientProvider client={queryClient}>
      <DeviceProvider value={platform === "pc" ? { platform: "pc", widthClass: "tabletWide" } : { platform: "app", widthClass: "phone" }}>
        <MemoryRouter initialEntries={[initial]}>
          <Bots />
          <Probe />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
  return { invalidate };
}

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const grouped = async () => {
  await screen.findByRole("table", { name: "Agents" });
  fireEvent.click(screen.getByRole("button", { name: "View" }));
  fireEvent.click(await screen.findByRole("menuitemcheckbox", { name: /Group by department/ }));
  return screen.findByRole("heading", { name: "Research" });
};

describe("the list below 1024 px", () => {
  it("draws the agents as cards by department, with their harness and state, and opens one", async () => {
    renderBots("/agents", {}, "app");
    expect(await screen.findByRole("heading", { name: "Research" })).toBeInTheDocument();
    const card = screen.getByRole("button", { name: /^Analyst/ });
    expect(card).toHaveTextContent("Idle");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(/^\d+ agents$/)).toBeInTheDocument();
    fireEvent.click(card);
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/agents/analyst"));
  });

  it("finds an agent from the bar at the bottom and says when none matches", async () => {
    renderBots("/agents", {}, "app");
    await screen.findByRole("button", { name: /^Analyst/ });
    fireEvent.change(screen.getByRole("searchbox", { name: "Find an agent" }), { target: { value: "nobody" } });
    expect(await screen.findByRole("heading", { name: "No agent matches" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByRole("button", { name: /^Analyst/ })).toBeInTheDocument();
  });

  it("makes an agent from the New agent button and hires from the templates", async () => {
    renderBots("/agents", {}, "app");
    await screen.findByRole("button", { name: /^Analyst/ });
    fireEvent.click(screen.getByRole("button", { name: "New agent" }));
    expect(await screen.findByRole("dialog", { name: "New agent" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: /^Hire a template/ }));
    expect(await screen.findByText("Quant Researcher")).toBeInTheDocument();
  });

  it("is Build your team while there is only the chief of staff", async () => {
    renderBots("/agents", { bots: { ...FIXTURE_BOTS_LIST, items: FIXTURE_BOTS_LIST.items.filter((bot) => bot.kind === "father"), total: 1 } }, "app");
    expect(await screen.findByRole("heading", { name: "Build your team", level: 1 })).toBeInTheDocument();
    expect(await screen.findByText("Quant Researcher")).toBeInTheDocument();
  });

  it("says why the agents did not load", async () => {
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "list") ? { ok: false, schema: "vt.error.v1", error: { code: "INTERNAL", message: "the store is locked" } } : undefined) }, "app");
    expect(await screen.findByText("The agents did not load")).toBeInTheDocument();
    expect(screen.getByText("the store is locked")).toBeInTheDocument();
  });
});

describe("loading and reading again", () => {
  it("reads the list again on a timer with no mark and keeps the rows", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let list = FIXTURE_BOTS_LIST;
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "list") ? ok(list) : undefined) });
    await screen.findByRole("button", { name: "Open Analyst" });
    expect(callsOf("bots", "list")).toHaveLength(1);

    list = { ...FIXTURE_BOTS_LIST, items: [...FIXTURE_BOTS_LIST.items, { ...FIXTURE_BOT_HELPER, id: "newcomer", name: "Newcomer", enabled: true }], total: 5 };
    await vi.advanceTimersByTimeAsync(15_100);
    await waitFor(() => expect(callsOf("bots", "list")).toHaveLength(2));
    expect(await screen.findByRole("button", { name: "Open Newcomer" })).toBeInTheDocument();
    expect(screen.queryByText("Updating")).not.toBeInTheDocument();
  });
});

describe("delete an agent and manage departments (QA-04 BUG-11)", () => {
  const dialogOf = (name: string | RegExp) => screen.findByRole("dialog", { name });
  const askDelete = async (id: string) => {
    fireEvent.click(await screen.findByRole("button", { name: `Actions of ${id}` }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /^Delete/ }));
  };

  it("gives each agent's menu a Delete, and the chief of staff none", async () => {
    renderBots();
    fireEvent.click(await screen.findByRole("button", { name: "Actions of father" }));
    expect(await screen.findByRole("menuitem", { name: /Edit/ })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem", { name: /^Delete/ })).toBeNull();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    await askDelete("helper");
    expect(await dialogOf("Delete Helper?")).toBeInTheDocument();
  });

  it("asks first, says what happens, deletes without --purge, and reads the list and the sidebar again", async () => {
    let deleted = false;
    const { invalidate } = renderBots("/agents", {
      answer: (argv) => {
        if (starts(argv, "bots", "delete")) {
          deleted = true;
          return ok({ id: "scout", deleted: true, purged: false, trash: "bots/.trash/scout.20261212T000000Z" });
        }
        if (starts(argv, "bots", "list")) {
          return ok(deleted ? { ...FIXTURE_BOTS_LIST, items: FIXTURE_BOTS_LIST.items.filter((bot) => bot.id !== "scout"), total: 3 } : FIXTURE_BOTS_LIST);
        }
        return undefined;
      },
    });
    await askDelete("scout");
    const dialog = await dialogOf("Delete Scout?");
    expect(within(dialog).getByText("Scout, with its memory and files, moves to the trash of this computer. Its chats are kept. Its schedules stop.")).toBeInTheDocument();
    // There is one way to delete: into the trash (O-7).
    expect(within(dialog).queryByRole("checkbox")).toBeNull();
    // Nothing is sent before the person confirms.
    expect(callsOf("bots", "delete")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsOf("bots", "delete")).toHaveLength(1));
    expect(callsOf("bots", "delete")[0]).toEqual(["bots", "delete", "--", "scout"]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open Scout" })).toBeNull());
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["bots"] });
  });

  it("says in Vietnamese too what goes and what stays", () => {
    expect(translate("Scout, with its memory and files, moves to the trash of this computer. Its chats are kept. Its schedules stop.", "vi")).toBe(
      "Scout, cùng bộ nhớ và tệp của nó, được chuyển vào thùng rác của máy này. Các chat của nó được giữ lại. Lịch của nó dừng.",
    );
  });

  it("cancels without sending, and shows a refusal inside the dialog", async () => {
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "delete") ? fail("BOT_NOT_FOUND", "bot 'scout' was not found.") : undefined) });
    await askDelete("scout");
    fireEvent.click(within(await dialogOf("Delete Scout?")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(callsOf("bots", "delete")).toHaveLength(0);

    await askDelete("scout");
    const dialog = await dialogOf("Delete Scout?");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    expect(await within(dialog).findByText("bot 'scout' was not found.")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Delete Scout?" })).toBeInTheDocument();
  });

  it("makes a department from a name: its id follows the name, and nothing is sent when the id is reserved", async () => {
    renderBots();
    await screen.findByRole("table", { name: "Agents" });
    fireEvent.click(screen.getByRole("button", { name: "New department" }));
    const dialog = await dialogOf("New department");
    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Risk Desk" } });
    expect(within(dialog).getByLabelText("Id")).toHaveValue("risk-desk");
    fireEvent.change(within(dialog).getByLabelText("What it is for"), { target: { value: "Watches exposure." } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create department" }));
    await waitFor(() => expect(callsOf("departments", "create")).toHaveLength(1));
    expect(callsOf("departments", "create")[0]).toEqual(["departments", "create", "--name", "Risk Desk", "--description", "Watches exposure.", "--", "risk-desk"]);

    fireEvent.click(screen.getByRole("button", { name: "New department" }));
    const again = await dialogOf("New department");
    fireEvent.change(within(again).getByLabelText("Name"), { target: { value: "Audit" } });
    expect(within(again).getByText(/is reserved/)).toBeInTheDocument();
    expect(within(again).getByRole("button", { name: "Create department" })).toBeDisabled();
  });

  it("groups by department: the chief first, each department with its head, an empty one still listed, then the rest", async () => {
    renderBots();
    await grouped();
    const headings = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
    expect(headings).toEqual(["Chief of staff", "Research", "Operations", "No department"]);
    expect(screen.getByText(/2 agents · head: Analyst/)).toBeInTheDocument();
    expect(screen.getByText("No agents in this department yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Actions for Chief of staff" })).toBeNull();
  });

  it("renames a department and changes its head, sending only what changed", async () => {
    renderBots("/agents", {
      answer: (argv) =>
        starts(argv, "departments", "show") ? ok({ id: "research", name: "Research", description: "Ideas and backtests.", head: "analyst", members: ["analyst", "scout"], position: 0, created_at: "", updated_at: "" }) : undefined,
    });
    await grouped();
    fireEvent.click(screen.getByRole("button", { name: "Actions for Research" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Edit department/ }));
    const dialog = await dialogOf("Edit Research");
    const name = await within(dialog).findByLabelText("Name");
    await waitFor(() => expect(within(dialog).getByLabelText("What it is for")).toHaveValue("Ideas and backtests."));
    expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(name, { target: { value: "Research lab" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(callsOf("departments", "edit")).toHaveLength(1));
    expect(callsOf("departments", "edit")[0]).toEqual(["departments", "edit", "--name", "Research lab", "--", "research"]);
  });

  it("deletes a department: its bots move to another one or are left with none, and an empty one just goes", async () => {
    renderBots();
    await grouped();
    fireEvent.click(screen.getByRole("button", { name: "Actions for Research" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete department/ }));
    const dialog = await dialogOf("Delete Research?");
    expect(within(dialog).getByText("Research has 2 agents. The agents are not deleted.")).toBeInTheDocument();
    await within(dialog).findByRole("combobox", { name: "What happens to its agents" });
    expect(within(dialog).queryByText(/\bbots?\b/i)).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete department" }));
    await waitFor(() => expect(callsOf("departments", "delete")).toHaveLength(1));
    expect(callsOf("departments", "delete")[0]).toEqual(["departments", "delete", "--force", "--", "research"]);
  });

  it("deletes an empty department with no option", async () => {
    renderBots();
    await grouped();
    fireEvent.click(screen.getByRole("button", { name: "Actions for Operations" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete department/ }));
    const dialog = await dialogOf("Delete Operations?");
    expect(within(dialog).getByText("The department has no agents. Deleting it removes the department only.")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete department" }));
    await waitFor(() => expect(callsOf("departments", "delete")).toHaveLength(1));
    expect(callsOf("departments", "delete")[0]).toEqual(["departments", "delete", "--", "ops"]);
  });

  it("says in the form of an empty department that it has no agents to pick a head from", async () => {
    renderBots("/agents", {
      answer: (argv) => (starts(argv, "departments", "show") ? ok({ id: "ops", name: "Operations", description: "", head: null, members: [], position: 1, created_at: "", updated_at: "" }) : undefined),
    });
    await grouped();
    fireEvent.click(screen.getByRole("button", { name: "Actions for Operations" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Edit|Rename/ }));
    expect(await screen.findByText("A department with no agents has no head to pick.")).toBeInTheDocument();
  });

  it("offers none of this on a phone", async () => {
    renderBots("/agents", {}, "app");
    await screen.findByRole("button", { name: /^Analyst/ });
    expect(screen.queryByRole("button", { name: /Actions for/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "New department" })).toBeNull();
  });
});

describe("the word for an agent", () => {
  it("is on the button of a chat that did not open", async () => {
    setTransport({ run: async () => fail("INTERNAL", "the store is locked"), stream: () => ({ cancel() {}, done: new Promise(() => undefined) }) });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={["/chat?bot=scout"]}>
          <Chat />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("button", { name: "Back to the agent" })).toBeInTheDocument();
  });

  it.each([
    "Back to the agent",
    "The agent's own",
    "Agent disabled",
    "Unknown agent",
    "A department with no agents has no head to pick.",
    "The department has no agents. Deleting it removes the department only.",
    "Research has 2 agents. The agents are not deleted.",
    "Research has 1 agent. The agents are not deleted.",
    "What happens to its agents",
    "Move the agents to Operations",
    // The English of these never said bot; the Vietnamese did.
    "Name or what it does",
    "Scout. Its row below shows it.",
    "What it does",
    "Pick what it does.",
    "It has no chats, skills of its own or files yet. Start a chat with it to begin.",
    "No chat yet. Its Home chat starts when you first talk to it.",
  ])("is agent in the Vietnamese of '%s'", (text) => {
    const vietnamese = translate(text, "vi");
    expect(vietnamese).not.toBe(text);
    expect(vietnamese).toMatch(/\bagent\b/i);
    expect(vietnamese).not.toMatch(/\bbots?\b/i);
  });
});
