import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { onDockAsk } from "../src/components/dock/dockAsk";
import { DeviceProvider } from "../src/design/primitives";
import { SkillsSection } from "../src/screens/bot-detail/SkillsSection";
import type { SkillListRow, SkillsListData } from "../src/screens/bot-detail/skills";

// The Skills tab of an agent (UX-08j, design agent-skills) over `bots skills list|show|delete` and `bots shared-skills`: each
// state of the design (ready, loading, empty, error, large, filtered, install box, file open, confirm share, delete and
// delete shared) as the PC answers it.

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
    expect(screen.getByText("3 of 4 skills in use. Shared 2 of 50.")).toBeInTheDocument();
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
    expect(await screen.findByText("No skills yet")).toBeInTheDocument();
    expect(screen.getByText("Ask Analyst to write one with the prompt above.")).toBeInTheDocument();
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
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(callsOf("bots", "skills", "delete")[0]?.argv).toEqual(["bots", "skills", "delete", "--", "analyst", "weekly-report"]));
    fireEvent.click(screen.getByRole("button", { name: "Actions of schedules" }));
    await screen.findByRole("menuitem", { name: /Copy name/ });
    expect(screen.queryByRole("menuitem", { name: /Delete/ })).toBeNull();
  });
});
