import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { onDockAsk } from "../src/components/dock/dockAsk";
import { DeviceProvider } from "../src/design/primitives";
import { SkillsSection } from "../src/screens/bot-detail/SkillsSection";
import type { SkillListRow, SkillsListData } from "../src/screens/bot-detail/skills";

// The Skills tab of an agent (UX-08j, UX11-35, design agent-skills) over `bots skills list|show|delete|enable|disable` and
// `bots shared-skills`: each state of the design (ready, loading, empty, error, large, filtered, install box, file open,
// confirm share, delete and delete shared, the switch, blocked, New, and the share the agent asked for) as the PC answers it.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const skill = (name: string, source: "own" | "shared" | "builtin", over: Partial<SkillListRow> = {}): SkillListRow => ({
  name,
  description: `What ${name} does.`,
  bytes: 100,
  sha256: "a".repeat(64),
  updated_at: null,
  valid: true,
  problem: null,
  source,
  builtin: source === "builtin",
  overridden: null,
  ...over,
});

const LIST: SkillsListData = {
  bot_id: "analyst",
  items: [skill("weekly-report", "own"), skill("fees", "shared"), skill("schedules", "builtin")],
  hidden: [skill("weekly-report", "shared", { overridden: "own" })],
};

const seen: { argv: string[]; stdin?: string | undefined }[] = [];
const callsOf = (...prefix: string[]) => seen.filter((call) => starts(call.argv, ...prefix));

function transport(answer: (argv: string[]) => Envelope | Promise<Envelope> | undefined = () => undefined): Transport {
  return {
    async run(argv, stdin) {
      seen.push({ argv, stdin });
      const own = await answer(argv);
      if (own !== undefined) return own;
      if (starts(argv, "bots", "skills", "list")) return ok(LIST);
      if (starts(argv, "bots", "skills", "show")) return ok({ bot_id: "analyst", name: argv.at(-1), description: "", text: `---\nname: ${argv.at(-1)}\n---\nDo it.`, bytes: 10, sha256: "b", updated_at: "" });
      if (starts(argv, "bots", "shared-skills", "list")) return ok({ items: [{ name: "fees" }, { name: "weekly-report" }], total: 2 });
      return ok({ name: argv.at(-1), deleted: true });
    },
    stream() {
      throw new Error("no stream");
    },
  };
}

function show(answer?: (argv: string[]) => Envelope | Promise<Envelope> | undefined) {
  setTransport(transport(answer));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <SkillsSection agent="analyst" name="Analyst" now={() => "2026-12-18T00:00:00Z"} onAskNow={(prompt) => window.dispatchEvent(new CustomEvent("vt-dock-ask", { detail: { bot: "analyst", draft: prompt } }))} />
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
});

describe("the Skills tab", () => {
  it("ready: every skill with its source, the one a higher source hides, and a chip with a count for each source", async () => {
    show();
    const list = await screen.findByRole("list", { name: "Skills" });
    expect(within(list).getAllByText("weekly-report")).toHaveLength(2);
    expect(within(list).getByText("Overridden by own")).toBeInTheDocument();
    expect(within(list).getByText("Built in")).toBeInTheDocument();
    for (const name of ["All 4", "Own 1", "Shared 2", "Built in 1"]) {
      expect(screen.getByRole("radio", { name })).toBeInTheDocument();
    }
    expect(screen.getByText("3 of 3 skills on. Shared 2 of 50.")).toBeInTheDocument();
  });

  it("loading, then error with Try again", async () => {
    let refuse = true;
    show((argv) => (starts(argv, "bots", "skills", "list") && refuse ? fail("BOT_NOT_FOUND", "no bot analyst") : undefined));
    expect(screen.getByRole("status", { name: "Loading the skills" })).toBeInTheDocument();
    expect(await screen.findByText("The skills did not load")).toBeInTheDocument();
    expect(screen.getByText("no bot analyst")).toBeInTheDocument();
    refuse = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("list", { name: "Skills" })).toBeInTheDocument();
  });

  it("empty: no skill yet asks the agent to write one", async () => {
    show((argv) => (starts(argv, "bots", "skills", "list") ? ok({ bot_id: "analyst", items: [], hidden: [] }) : undefined));
    expect(await screen.findByText("This agent has only built-in skills. Ask it to write one of its own with the prompt above.")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Skills" })).toBeNull();
  });

  it("filtered: a source chip and the search narrow the list", async () => {
    show();
    await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(screen.getByRole("radio", { name: "Shared 2" }));
    const list = screen.getByRole("list", { name: "Skills" });
    expect(within(list).getByText("fees")).toBeInTheDocument();
    expect(within(list).queryByText("schedules")).toBeNull();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search skills" }), { target: { value: "zzz" } });
    expect(screen.getByText("No skill matches")).toBeInTheDocument();
  });

  it("large: 90 skills draw 40, and Show more adds 40", async () => {
    const many = Array.from({ length: 90 }, (_, at) => skill(`skill-${String(at).padStart(2, "0")}`, "own"));
    show((argv) => (starts(argv, "bots", "skills", "list") ? ok({ bot_id: "analyst", items: many, hidden: [] }) : undefined));
    const list = await screen.findByRole("list", { name: "Skills" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(40);
    expect(screen.getByText("40 of 90 shown")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(within(screen.getByRole("list", { name: "Skills" })).getAllByRole("listitem")).toHaveLength(80);
  });

  it("install box: the prompt names the skill, and Ask now opens the agent's chat in the dock with it", async () => {
    const asked: { bot: string; draft: string }[] = [];
    const stop = onDockAsk((ask) => asked.push(ask));
    show();
    await screen.findByRole("list", { name: "Skills" });
    const ask = screen.getByRole("button", { name: "Ask Analyst now" });
    expect(ask).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Skill name" }), { target: { value: "Weekly Fees" } });
    expect(screen.getByText(/lower case letters/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Skill name" }), { target: { value: "weekly-fee-check" } });
    expect(screen.getByText(/Install a skill named weekly-fee-check with this SKILL\.md:/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Ask Analyst now" }));
    expect(asked).toHaveLength(1);
    expect(asked[0]?.draft.split("\n")[0]).toBe("Install a skill named weekly-fee-check with this SKILL.md:");
    stop();
  });

  it("the prompt is copied with Copy prompt, a note says who writes skills, and a row's menu shows its file", async () => {
    show();
    const list = await screen.findByRole("list", { name: "Skills" });
    expect(screen.getByRole("button", { name: /Copy prompt/ })).toBeInTheDocument();
    expect(screen.getByText(/^Skills are written by the agent itself/)).toBeInTheDocument();
    expect(within(list).getAllByRole("listitem").every((row) => row.querySelector("svg") !== null)).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Actions of weekly-report" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Show SKILL\.md/ }));
    expect(await screen.findByText(/Do it\./)).toBeInTheDocument();
  });

  it("a skill the agent has just written is New, and the badge is read aloud", async () => {
    show((argv) => (starts(argv, "bots", "skills", "list") ? ok({ bot_id: "analyst", items: [skill("fresh-one", "own", { new: true })], hidden: [] }) : undefined));
    const badge = await screen.findByText("New");
    expect(badge.closest("[role=status],[aria-live]")).not.toBeNull();
  });

  it("file open: the SKILL.md is read when it is opened", async () => {
    show();
    await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(screen.getAllByRole("button", { name: /SKILL\.md/ })[0] as HTMLElement);
    expect(await screen.findByText(/Do it\./)).toBeInTheDocument();
    expect(callsOf("bots", "skills", "show").at(-1)?.argv).toEqual(["bots", "skills", "show", "--", "analyst", "weekly-report"]);
  });

  it("confirm share: an own skill joins all agents only after the person's yes", async () => {
    show();
    await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of weekly-report" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Share with all agents/ }));
    expect(screen.getByText("Share this skill with all agents?")).toBeInTheDocument();
    expect(callsOf("bots", "shared-skills", "set")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Share with all" }));
    expect(await screen.findByText("weekly-report is shared with all agents")).toBeInTheDocument();
    const set = callsOf("bots", "shared-skills", "set")[0];
    expect(set?.argv).toEqual(["bots", "shared-skills", "set", "--", "weekly-report", "-"]);
    expect(set?.stdin).toContain("name: weekly-report");
  });

  it("confirm share refused: the card says why and stays", async () => {
    show((argv) => (starts(argv, "bots", "shared-skills", "set") ? fail("BOT_LIMIT", "There are 50 shared skills already.") : undefined));
    await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of weekly-report" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Share with all agents/ }));
    fireEvent.click(screen.getByRole("button", { name: "Share with all" }));
    expect(await screen.findByText("There are 50 shared skills already.")).toBeInTheDocument();
    expect(screen.getByText("Share this skill with all agents?")).toBeInTheDocument();
  });

  it("delete shared confirm: every agent loses it, and the shared skill is deleted", async () => {
    show();
    await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of fees" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete for all agents/ }));
    const dialog = await screen.findByRole("dialog", { name: "Delete the shared skill fees?" });
    expect(within(dialog).getByText(/Every agent loses fees, not only Analyst/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete for all agents" }));
    expect(await screen.findByText("fees is deleted for all agents")).toBeInTheDocument();
    expect(callsOf("bots", "shared-skills", "delete")[0]?.argv).toEqual(["bots", "shared-skills", "delete", "--", "fees"]);
  });

  it("delete confirm: an own skill is deleted from the agent's folder; a built-in one has no Delete", async () => {
    show();
    await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(screen.getByRole("button", { name: "Actions of weekly-report" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /^Delete$/ }));
    const dialog = await screen.findByRole("dialog", { name: "Delete weekly-report?" });
    expect(within(dialog).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsOf("bots", "skills", "delete")[0]?.argv).toEqual(["bots", "skills", "delete", "--", "analyst", "weekly-report"]));
    fireEvent.click(screen.getByRole("button", { name: "Actions of schedules" }));
    await screen.findByRole("menuitem", { name: /Copy name/ });
    expect(screen.queryByRole("menuitem", { name: /Delete/ })).toBeNull();
  });

  it("the switch turns a skill off for this agent with `bots skills disable`, and on again with `enable`", async () => {
    let fees = true;
    show((argv) => {
      if (starts(argv, "bots", "skills", "disable") || starts(argv, "bots", "skills", "enable")) {
        fees = argv[2] === "enable";
        return ok({ bot_id: "analyst", name: "fees", enabled: fees, changed: true });
      }
      return starts(argv, "bots", "skills", "list") ? ok({ ...LIST, items: LIST.items.map((item) => (item.name === "fees" ? { ...item, enabled: fees } : item)) }) : undefined;
    });
    const list = await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(within(list).getByRole("switch", { name: "fees" }));
    await waitFor(() => expect(callsOf("bots", "skills", "disable")).toHaveLength(1));
    expect(callsOf("bots", "skills", "disable")[0]?.argv).toEqual(["bots", "skills", "disable", "--", "analyst", "fees"]);
    expect(await screen.findByText("2 of 3 skills on. Shared 2 of 50.")).toBeInTheDocument();
    expect(within(list).getByRole("switch", { name: "fees" })).not.toBeChecked();
    fireEvent.click(within(list).getByRole("switch", { name: "fees" }));
    await waitFor(() => expect(callsOf("bots", "skills", "enable")[0]?.argv).toEqual(["bots", "skills", "enable", "--", "analyst", "fees"]));
    expect(await screen.findByText("3 of 3 skills on. Shared 2 of 50.")).toBeInTheDocument();
  });

  it("a refused switch goes back and says why", async () => {
    show((argv) => (starts(argv, "bots", "skills", "disable") ? fail("BOT_INVALID", "skill 'fees' of bot 'analyst' not found") : undefined));
    const list = await screen.findByRole("list", { name: "Skills" });
    fireEvent.click(within(list).getByRole("switch", { name: "fees" }));
    expect(await screen.findByText("skill 'fees' of bot 'analyst' not found")).toBeInTheDocument();
    expect(within(list).getByRole("switch", { name: "fees" })).toBeChecked();
  });

  it("blocked: the reason in place of the description and a switch that stays off; New marks one the agent just wrote", async () => {
    show((argv) =>
      starts(argv, "bots", "skills", "list")
        ? ok({ ...LIST, items: [skill("weekly-report", "own", { new: true }), skill("run-backtest", "builtin", { enabled: false, blocked_reason: "Cannot start runs: this agent only reads." })] })
        : undefined,
    );
    const list = await screen.findByRole("list", { name: "Skills" });
    expect(within(list).getByText("Cannot start runs: this agent only reads.")).toBeInTheDocument();
    const blocked = within(list).getByRole("switch", { name: "run-backtest, not available" });
    expect(blocked).toBeDisabled();
    expect(blocked).not.toBeChecked();
    expect(within(list).getByText("New")).toBeInTheDocument();
    expect(screen.getByText("1 of 2 skills on. Shared 2 of 50.")).toBeInTheDocument();
  });

  it("the share the agent asked for: Share with all approves it, Deny says no", async () => {
    const request = { id: "sr_1", bot_id: "analyst", skill: "weekly-note", action: "add", state: "pending", description: "Writes the weekly note.", requested_at: "2026-12-18T00:00:00Z" };
    let pending = [request];
    show((argv) => {
      if (starts(argv, "bots", "shared-skills", "pending")) return ok({ items: pending, total: pending.length });
      if (starts(argv, "bots", "shared-skills", "approve") || starts(argv, "bots", "shared-skills", "deny")) {
        pending = [];
        return ok({ ...request, state: argv[2] === "approve" ? "approved" : "denied" });
      }
      return undefined;
    });
    expect(await screen.findByText("Share this skill with all agents?")).toBeInTheDocument();
    expect(screen.getByText("Asked by Analyst")).toBeInTheDocument();
    expect(screen.getByText("Writes the weekly note.")).toBeInTheDocument();
    expect(callsOf("bots", "shared-skills", "pending")[0]?.argv).toEqual(["bots", "shared-skills", "pending", "--bot", "analyst"]);
    fireEvent.click(screen.getByRole("button", { name: "Share with all" }));
    expect(await screen.findByText("weekly-note is shared with all agents")).toBeInTheDocument();
    expect(callsOf("bots", "shared-skills", "approve")[0]?.argv).toEqual(["bots", "shared-skills", "approve", "--", "sr_1"]);
    await waitFor(() => expect(screen.queryByText("Share this skill with all agents?")).toBeNull());
  });

  it("the delete the agent asked for, denied", async () => {
    const request = { id: "sr_2", bot_id: "analyst", skill: "fees", action: "delete", state: "pending", requested_at: "2026-12-18T00:00:00Z" };
    show((argv) => {
      if (starts(argv, "bots", "shared-skills", "pending")) return ok({ items: callsOf("bots", "shared-skills", "deny").length > 0 ? [] : [request], total: 1 });
      if (starts(argv, "bots", "shared-skills", "deny")) return ok({ ...request, state: "denied" });
      return undefined;
    });
    expect(await screen.findByText("Delete this skill from all agents?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    expect(await screen.findByText("The request for fees is denied")).toBeInTheDocument();
    expect(callsOf("bots", "shared-skills", "deny")[0]?.argv).toEqual(["bots", "shared-skills", "deny", "--", "sr_2"]);
    expect(callsOf("bots", "shared-skills", "approve")).toHaveLength(0);
  });
});
