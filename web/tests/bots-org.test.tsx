import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DockSession } from "../src/api/dock-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { translate } from "../src/i18n/translate";
import { DeviceProvider } from "../src/design/primitives";
import { Bots } from "../src/pages/Bots";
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

describe("the phone's list", () => {
  it("draws the app's grouped list on a phone, which creates no bot", async () => {
    renderBots("/agents", {}, "app");
    expect(await screen.findByRole("list", { name: "Research bots" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New bot" })).not.toBeInTheDocument();
    expect(screen.getByText("Create and edit bots on the PC.")).toBeInTheDocument();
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
    await askDelete("scout");
    const dialog = await dialogOf("Delete Scout?");
    fireEvent.click(within(dialog).getByRole("checkbox", { name: /Delete for good/ }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete for good" }));
    await waitFor(() => expect(callsOf("bots", "delete")).toHaveLength(1));
    expect(callsOf("bots", "delete")[0]).toEqual(["bots", "delete", "--purge", "--", "scout"]);
  });

  it("says what the box does: the directory moves to bots/.trash until Delete for good is ticked, then it is removed (QA-05 N-05)", async () => {
    renderBots();
    await askDelete("scout");
    const dialog = await dialogOf("Delete Scout?");
    const box = within(dialog).getByRole("checkbox", { name: /Delete for good/ });
    expect(within(dialog).getByText("The bot directory moves to bots/.trash. Its chats stay.")).toBeInTheDocument();
    fireEvent.click(box);
    expect(within(dialog).getByText("The bot directory is removed from the disk. Its chats stay.")).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("moves to bots/.trash");
    fireEvent.click(box);
    expect(within(dialog).getByText("The bot directory moves to bots/.trash. Its chats stay.")).toBeInTheDocument();
  });

  it("says it in Vietnamese too, for the box ticked and not", () => {
    expect(translate("The bot directory moves to bots/.trash. Its chats stay.", "vi")).toBe("Thư mục của bot được chuyển vào bots/.trash. Các chat của nó vẫn còn.");
    expect(translate("The bot directory is removed from the disk. Its chats stay.", "vi")).toBe("Thư mục của bot bị xóa khỏi ổ đĩa. Các chat của nó vẫn còn.");
  });

  it("cancels without sending, and shows a refusal inside the dialog", async () => {
    renderBots("/agents", { answer: (argv) => (starts(argv, "bots", "delete") ? fail("BOT_NOT_FOUND", "bot 'scout' was not found.") : undefined) });
    await askDelete("scout");
    fireEvent.click(within(await dialogOf("Delete Scout?")).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(callsOf("bots", "delete")).toHaveLength(0);

    await askDelete("scout");
    const dialog = await dialogOf("Delete Scout?");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete bot" }));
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
    expect(within(dialog).getByText(/Research has 2 bots. The bots are not deleted./)).toBeInTheDocument();
    await within(dialog).findByRole("combobox", { name: "What happens to its bots" });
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
