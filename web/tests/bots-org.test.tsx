import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockSession } from "../src/api/dock-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { translate } from "../src/i18n/translate";
import { DeviceProvider } from "../src/design/primitives";
import { pickValue } from "../src/design/primitives/testing";
import { Bots } from "../src/pages/Bots";
import {
  FIXTURE_BOT_ANALYST,
  FIXTURE_BOT_HELPER,
  FIXTURE_BOTS_LIST,
  FIXTURE_BOTS_LIST_ONLY_FATHER,
  FIXTURE_DEPARTMENTS_LIST,
  FIXTURE_DEPARTMENTS_LIST_EMPTY,
} from "./fixtures/bots";

// The Bots page (Spec 16 section 18.21): the design's list over `bots list`, `departments list` and `chat sessions list`,
// by department, with New bot as the dialog of Spec 39 section 8.2: no id is asked.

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
      if (starts(argv, "bots", "create")) return ok({ ...FIXTURE_BOT_ANALYST, id: "quant-researcher", name: "Quant Researcher", department: null, is_head: false });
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

describe("the Bots page", () => {
  it("draws its loading part with its name on the first read, then the bots", async () => {
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "list") ? new Promise<Envelope>((resolve) => setTimeout(() => resolve(ok(FIXTURE_BOTS_LIST)), 50)) : undefined) });

    const part = screen.getByLabelText("Loading the bots");
    expect(part).toHaveAttribute("role", "status");
    expect(part).toHaveAttribute("data-shape", "table");
    expect(await screen.findByRole("heading", { name: "Chief of staff" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the bots")).not.toBeInTheDocument();
  });

  it("lists the chief first, then each department with its head first, then the bots without one", async () => {
    renderBots();
    await screen.findByRole("heading", { name: "Chief of staff" });

    const headings = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
    // Operations has no bots: it is still listed, so it can be renamed or deleted (QA-04 BUG-11).
    expect(headings).toEqual(["Chief of staff", "Research", "Operations", "No department"]);
    expect(screen.getByText("4 bots in 1 department")).toBeInTheDocument();
    expect(screen.getByText(/2 bots · head: Analyst/)).toBeInTheDocument();

    const research = screen.getByRole("list", { name: "Research bots" });
    const names = within(research).getAllByRole("listitem").map((item) => within(item).getAllByText(/^(Analyst|Scout)$/)[0]?.textContent);
    expect(names).toEqual(["Analyst", "Scout"]);
    // Where each bot answers from, whether it is on and its newest conversation.
    expect(within(research).getByText("claude · sonnet")).toBeInTheDocument();
    expect(within(research).getByText(/Last conversation: Morning check/)).toBeInTheDocument();
    expect(within(research).getByText(/No conversation yet/)).toBeInTheDocument();
    expect(within(research).getAllByText("Idle")).toHaveLength(2);
  });

  it("shows no id: a row names the bot and says what it does", async () => {
    renderBots();
    await screen.findByRole("heading", { name: "Research" });
    expect(screen.queryByText("analyst")).not.toBeInTheDocument();
    expect(screen.queryByText("@analyst")).not.toBeInTheDocument();
    expect(screen.getByText(/Reads the runs and writes weekly notes/)).toBeInTheDocument();
  });

  it("mutes a disabled bot and says it cannot be chatted with", async () => {
    renderBots();
    const group = await screen.findByRole("list", { name: "No department bots" });
    const row = within(group).getAllByRole("listitem")[0]!;
    expect(within(row).getByText("Cannot be chatted with")).toBeInTheDocument();
    expect(within(row).getByText("Off")).toBeInTheDocument();
    // The name is drawn in the muted tone.
    expect(within(row).getByText("Helper")).toHaveAttribute("data-tone", "muted");
    const analyst = within(screen.getByRole("list", { name: "Research bots" })).getAllByRole("listitem")[0]!;
    expect(within(analyst).getByText("Analyst")).toHaveAttribute("data-tone", "default");
  });

  it("opens a bot's page from its row", async () => {
    renderBots();
    const research = await screen.findByRole("list", { name: "Research bots" });
    fireEvent.click(within(research).getByRole("button", { name: /Open Scout/ }));
    expect(screen.getByTestId("location")).toHaveTextContent("/agents/scout");
  });

  it("names the Schedules page from its button", async () => {
    renderBots();
    await screen.findByRole("heading", { name: "Chief of staff" });
    fireEvent.click(screen.getByRole("button", { name: "Schedules" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/agents/schedules");
  });

  it("says a PC with only the chief has no bots yet", async () => {
    renderBots("/agents", { bots: FIXTURE_BOTS_LIST_ONLY_FATHER, departments: FIXTURE_DEPARTMENTS_LIST_EMPTY });
    expect(await screen.findByText("No bots yet")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Chief of staff" })).toBeInTheDocument();
  });

  it("shows the refusal with Try again when the list does not load, and loads it again", async () => {
    let failing = true;
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "list") && failing ? fail("INTERNAL", "The bot store is locked.") : undefined) });
    expect(await screen.findByText("The bots did not load")).toBeInTheDocument();
    expect(screen.getByText("The bot store is locked.")).toBeInTheDocument();

    failing = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { name: "Chief of staff" })).toBeInTheDocument();
  });

  it("draws the app's grouped list on a phone, which creates no bot", async () => {
    renderBots("/agents", {}, "app");
    expect(await screen.findByRole("list", { name: "Research bots" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New bot" })).not.toBeInTheDocument();
    expect(screen.getByText("Create and edit bots on the PC.")).toBeInTheDocument();
  });
});

describe("New bot", () => {
  async function openDialog(initial = "/agents") {
    const view = renderBots(initial);
    await screen.findByRole("heading", { name: "Chief of staff" });
    return view;
  }

  it("asks a name and what the bot does, with no id, and sends no id", async () => {
    const { invalidate } = await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "New bot" }));
    const dialog = await screen.findByRole("dialog", { name: "New bot" });
    await waitFor(() => expect(within(dialog).getByLabelText("Name")).toBeInTheDocument());

    expect(within(dialog).queryByLabelText(/^(Bot )?id$/i)).not.toBeInTheDocument();
    expect(within(dialog).queryByText(/\bid\b/i)).not.toBeInTheDocument();
    // The first template is picked; the rest of the choices wait under More.
    expect(within(dialog).getByText("Writes and tests alphas.")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Department")).not.toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText("Name"), { target: { value: "Scout 2" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create bot" }));

    await waitFor(() => expect(callsOf("bots", "create")).toHaveLength(1));
    expect(callsOf("bots", "create")[0]).toEqual(["bots", "create", "--template", "quant-researcher", "--name", "Scout 2"]);
    // The page of the new bot opens, by the id the command made, and the other lists read again.
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/agents/quant-researcher"));
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["bots"] });
  });

  it("sends only what was filled in: the template alone for an empty name", async () => {
    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "New bot" }));
    const dialog = await screen.findByRole("dialog", { name: "New bot" });
    await waitFor(() => expect(within(dialog).getByLabelText("Name")).toBeInTheDocument());
    pickValue("What it does", "ops-watch", dialog);
    fireEvent.click(within(dialog).getByRole("button", { name: "Create bot" }));

    await waitFor(() => expect(callsOf("bots", "create")).toHaveLength(1));
    expect(callsOf("bots", "create")[0]).toEqual(["bots", "create", "--template", "ops-watch"]);
  });

  it("sends the department and the harness from More, and offers only ready harnesses", async () => {
    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "New bot" }));
    const dialog = await screen.findByRole("dialog", { name: "New bot" });
    await waitFor(() => expect(within(dialog).getByLabelText("Name")).toBeInTheDocument());
    fireEvent.click(within(dialog).getByRole("button", { name: "More" }));
    pickValue("Department", "research", dialog);
    pickValue("Answers with", "claude", dialog);
    fireEvent.click(within(dialog).getByRole("button", { name: "Create bot" }));

    await waitFor(() => expect(callsOf("bots", "create")).toHaveLength(1));
    expect(callsOf("bots", "create")[0]).toEqual(["bots", "create", "--template", "quant-researcher", "--department", "research", "--harness", "claude"]);
  });

  it("writes once for a double press on Create bot", async () => {
    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "New bot" }));
    const dialog = await screen.findByRole("dialog", { name: "New bot" });
    await waitFor(() => expect(within(dialog).getByLabelText("Name")).toBeInTheDocument());
    const create = within(dialog).getByRole("button", { name: "Create bot" });

    fireEvent.click(create);
    fireEvent.click(create);

    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/agents/quant-researcher"));
    expect(callsOf("bots", "create")).toHaveLength(1);
  });

  it("shows what the command refused and keeps the dialog open", async () => {
    setTransport(transport({ answer: (argv) => (starts(argv, "bots", "create") ? fail("BOT_INVALID", "the department 'nowhere' does not exist") : undefined) }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
          <MemoryRouter initialEntries={["/agents"]}>
            <Bots />
          </MemoryRouter>
        </DeviceProvider>
      </QueryClientProvider>,
    );
    await screen.findByRole("heading", { name: "Chief of staff" });
    fireEvent.click(screen.getByRole("button", { name: "New bot" }));
    const dialog = await screen.findByRole("dialog", { name: "New bot" });
    await waitFor(() => expect(within(dialog).getByLabelText("Name")).toBeInTheDocument());
    fireEvent.click(within(dialog).getByRole("button", { name: "Create bot" }));

    expect(await within(dialog).findByText("The bot was not created")).toBeInTheDocument();
    expect(within(dialog).getByText("the department 'nowhere' does not exist")).toBeInTheDocument();
  });

  it("opens from /bots?new=1, which the sidebar's New bot links to, and drops the key when it closes", async () => {
    await openDialog("/agents?new=1");
    const dialog = await screen.findByRole("dialog", { name: "New bot" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "New bot" })).not.toBeInTheDocument());
    expect(screen.getByTestId("location").textContent).toBe("/agents");
  });
});

describe("loading and reading again", () => {
  it("reads the list again on a timer with no mark and keeps the rows", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let list = FIXTURE_BOTS_LIST;
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "list") ? ok(list) : undefined) });
    await screen.findByRole("heading", { name: "Chief of staff" });
    expect(callsOf("bots", "list")).toHaveLength(1);

    list = { ...FIXTURE_BOTS_LIST, items: [...FIXTURE_BOTS_LIST.items, { ...FIXTURE_BOT_HELPER, id: "newcomer", name: "Newcomer", enabled: true }], total: 5 };
    await vi.advanceTimersByTimeAsync(15_100);
    await waitFor(() => expect(callsOf("bots", "list")).toHaveLength(2));
    expect(await screen.findByText("Newcomer")).toBeInTheDocument();
    expect(screen.queryByText("Updating")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Loading the bots")).not.toBeInTheDocument();
  });
});

describe("delete a bot and manage departments (QA-04 BUG-11)", () => {
  const dialogOf = (name: string | RegExp) => screen.findByRole("dialog", { name });

  it("gives each bot a menu with Delete bot, and the chief of staff none", async () => {
    renderBots();
    await screen.findByRole("heading", { name: "Chief of staff" });
    expect(screen.queryByRole("button", { name: "Actions for Father" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Actions for Chief/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Actions for Analyst" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Actions for Helper" })).toBeInTheDocument();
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
    const research = await screen.findByRole("list", { name: "Research bots" });
    fireEvent.click(within(research).getByRole("button", { name: "Actions for Scout" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete bot/ }));
    const dialog = await dialogOf("Delete Scout?");
    expect(within(dialog).getByText("The bot directory moves to bots/.trash. Its chats stay.")).toBeInTheDocument();
    // Nothing is sent before the person confirms.
    expect(callsOf("bots", "delete")).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete bot" }));
    await waitFor(() => expect(callsOf("bots", "delete")).toHaveLength(1));
    expect(callsOf("bots", "delete")[0]).toEqual(["bots", "delete", "--", "scout"]);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(screen.queryByRole("button", { name: "Open Scout" })).toBeNull());
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["bots"] });
  });

  it("deletes for good with --purge only when the box is ticked", async () => {
    renderBots();
    const research = await screen.findByRole("list", { name: "Research bots" });
    fireEvent.click(within(research).getByRole("button", { name: "Actions for Scout" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete bot/ }));
    const dialog = await dialogOf("Delete Scout?");
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Delete for good/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete for good" }));
    await waitFor(() => expect(callsOf("bots", "delete")).toHaveLength(1));
    expect(callsOf("bots", "delete")[0]).toEqual(["bots", "delete", "--purge", "--", "scout"]);
  });

  it("says what the box does: the directory moves to bots/.trash until Delete for good is ticked, then it is removed (QA-05 N-05)", async () => {
    renderBots();
    const research = await screen.findByRole("list", { name: "Research bots" });
    fireEvent.click(within(research).getByRole("button", { name: "Actions for Scout" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete bot/ }));
    const dialog = await dialogOf("Delete Scout?");
    const box = within(dialog).getByRole("checkbox", { name: /Delete for good/ });
    expect(within(dialog).getByText("The bot directory moves to bots/.trash. Its chats stay.")).toBeInTheDocument();
    fireEvent.click(box);
    expect(within(dialog).getByText("The bot directory is removed from the disk. Its chats stay.")).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("moves to bots/.trash");
    fireEvent.click(box);
    expect(within(dialog).getByText("The bot directory moves to bots/.trash. Its chats stay.")).toBeInTheDocument();
    expect(within(dialog).queryByText("The bot directory is removed from the disk. Its chats stay.")).toBeNull();
  });

  it("says it in Vietnamese too, for the box ticked and not", () => {
    expect(translate("The bot directory moves to bots/.trash. Its chats stay.", "vi")).toBe("Thư mục của bot được chuyển vào bots/.trash. Các chat của nó vẫn còn.");
    expect(translate("The bot directory is removed from the disk. Its chats stay.", "vi")).toBe("Thư mục của bot bị xóa khỏi ổ đĩa. Các chat của nó vẫn còn.");
  });

  it("cancels without sending, and shows a refusal inside the dialog", async () => {
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "delete") ? fail("BOT_NOT_FOUND", "bot 'scout' was not found.") : undefined) });
    const research = await screen.findByRole("list", { name: "Research bots" });
    fireEvent.click(within(research).getByRole("button", { name: "Actions for Scout" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete bot/ }));
    fireEvent.click(within(await dialogOf("Delete Scout?")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(callsOf("bots", "delete")).toHaveLength(0);

    fireEvent.click(within(research).getByRole("button", { name: "Actions for Scout" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete bot/ }));
    const dialog = await dialogOf("Delete Scout?");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete bot" }));
    expect(await within(dialog).findByText("bot 'scout' was not found.")).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Delete Scout?" })).toBeInTheDocument();
  });

  it("makes a department from a name: its id follows the name, and nothing is sent when the id is reserved", async () => {
    renderBots();
    await screen.findByRole("heading", { name: "Chief of staff" });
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

  it("renames a department and changes its head, sending only what changed", async () => {
    renderBots("/agents", {
      answer: (argv) =>
        starts(argv, "departments", "show") ? ok({ id: "research", name: "Research", description: "Ideas and backtests.", head: "analyst", members: ["analyst", "scout"], position: 0, created_at: "", updated_at: "" }) : undefined,
    });
    await screen.findByRole("heading", { name: "Research" });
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
    await screen.findByRole("heading", { name: "Research" });
    fireEvent.click(screen.getByRole("button", { name: "Actions for Research" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete department/ }));
    const dialog = await dialogOf("Delete Research?");
    expect(within(dialog).getByText(/Research has 2 bots. The bots are not deleted./)).toBeInTheDocument();
    await within(dialog).findByRole("combobox", { name: "What happens to its bots" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete department" }));
    await waitFor(() => expect(callsOf("departments", "delete")).toHaveLength(1));
    expect(callsOf("departments", "delete")[0]).toEqual(["departments", "delete", "--force", "--", "research"]);
  });

  it("deletes an empty department with no option", async () => {
    renderBots();
    await screen.findByRole("heading", { name: "Operations" });
    fireEvent.click(screen.getByRole("button", { name: "Actions for Operations" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete department/ }));
    const dialog = await dialogOf("Delete Operations?");
    expect(within(dialog).getByText(/has no bots/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete department" }));
    await waitFor(() => expect(callsOf("departments", "delete")).toHaveLength(1));
    expect(callsOf("departments", "delete")[0]).toEqual(["departments", "delete", "--", "ops"]);
  });

  it("offers none of this on a phone", async () => {
    renderBots("/agents", {}, "app");
    await screen.findByRole("list", { name: "Research bots" });
    expect(screen.queryByRole("button", { name: /Actions for/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "New department" })).toBeNull();
  });
});
