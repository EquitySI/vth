import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, configure, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { BotInfo } from "../src/api/bots-types";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { Bots } from "../src/pages/Bots";
import { createArgv, modelIdOf } from "../src/screens/bots/agentsClient";
import { FIXTURE_BOT_ANALYST, FIXTURE_FATHER } from "./fixtures/bots";

// Build your team (UX11-34, design agent-templates and agent-hire): with only the chief of staff the Agents page lists the
// template agents; "Hire the whole team" or "Pick one" (then "Hire 2") open the Hire dialog, which sends one
// `bots create --template` after the other with the template's harness and model, shows the progress, and on a refusal
// keeps the hired ones and tries again only the ones that failed. A role that cannot be hired yet is greyed with its reason.

vi.setConfig({ testTimeout: 30_000 });
beforeAll(() => configure({ asyncUtilTimeout: 5000 }));

const ok = <T,>(data: T): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const template = (id: string, role: string, over: Record<string, unknown> = {}) => ({
  id,
  version: 1,
  name: `${role} agent`,
  description: `Does the ${role} work.`,
  skills: ["query-data"],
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
const TEMPLATES = [
  template("cio", "CIO", { head: true, department: "investment" }),
  template("quant-researcher", "Quant Researcher"),
  template("risk-manager", "Risk Manager", { harness: "codex", model: "" }),
  template("compliance", "Compliance", { available: false, reason: "Needs the audit file." }),
];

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
  models: name === "claude" ? [{ id: "claude-opus-5-5", name: "Opus 5.5", is_default: false }] : [],
  efforts: [],
  ...over,
});
const HARNESSES = [harness("claude"), harness("codex", { status: "not_signed_in", state: "signed-out", hint: "Sign in to Codex." })];

const FATHER: BotInfo = { ...FIXTURE_FATHER, replying: false, paused: false, last_spoke_at: null };

const seen: string[][] = [];
const creates = () => seen.filter((argv) => starts(argv, "bots", "create"));

interface Script {
  bots?: () => BotInfo[];
  create?: (argv: string[]) => Envelope | Promise<Envelope> | undefined;
}

function transport(script: Script): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      if (starts(argv, "bots", "list")) {
        const items = script.bots?.() ?? [FATHER];
        return ok({ items, total: items.length });
      }
      if (starts(argv, "departments", "list")) return ok({ items: [], total: 0 });
      if (starts(argv, "chat", "sessions", "list")) return ok({ items: [], total: 0 });
      if (starts(argv, "chat", "harnesses")) return ok({ items: HARNESSES });
      if (starts(argv, "bots", "templates", "list")) return ok({ items: TEMPLATES, total: TEMPLATES.length });
      if (starts(argv, "bots", "avatar")) return ok({ bot_id: argv.at(-1), style: 1, tint: null, picture: null });
      if (starts(argv, "bots", "create")) {
        const own = await script.create?.(argv);
        if (own) return own;
        const id = argv[argv.indexOf("--template") + 1] ?? "agent";
        return ok({ ...FIXTURE_BOT_ANALYST, id, name: id, template: id });
      }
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

function renderTeam(script: Script = {}) {
  setTransport(transport(script));
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queryClient}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={["/agents"]}>
          <Bots />
          <Probe />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  seen.length = 0;
  setTransport(null);
});

describe("Build your team", () => {
  it("is the page while only the chief of staff is there, with the roles and the ones not available yet", async () => {
    renderTeam();
    expect(await screen.findByRole("heading", { name: "Build your team" })).toBeInTheDocument();
    expect(await screen.findByText("Quant Researcher")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Not available yet" })).toBeInTheDocument();
    const soon = screen.getByRole("group", { name: "Compliance" });
    expect(within(soon).getByText("Needs the audit file.")).toBeInTheDocument();
    expect(screen.getByText("4 roles")).toBeInTheDocument();
  });

  it("searches the roles", async () => {
    renderTeam();
    await screen.findByText("Quant Researcher");
    fireEvent.change(screen.getByRole("searchbox", { name: "Search templates" }), { target: { value: "risk" } });
    await waitFor(() => expect(screen.queryByText("Quant Researcher")).toBeNull());
    expect(screen.getByText("Risk Manager")).toBeInTheDocument();
  });

  it("hires the whole team: one create per role with its harness and model, the progress, then Team hired", async () => {
    let hired: string[] = [];
    renderTeam({
      bots: () => [FATHER, ...hired.map((id) => ({ ...FIXTURE_BOT_ANALYST, id, name: id, template: id, replying: false, paused: false, last_spoke_at: null }))],
      create: (argv) => {
        hired = [...hired, argv[argv.indexOf("--template") + 1] ?? ""];
        return undefined;
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Hire the whole team" }));
    const dialog = await screen.findByRole("dialog", { name: "Hire 3 agents" });
    expect(within(dialog).queryByText("Compliance")).toBeNull();
    expect(within(dialog).getByText("A harness is not signed in")).toBeInTheDocument();
    expect(creates()).toHaveLength(0);
    fireEvent.click(within(dialog).getByRole("button", { name: "Hire 3 agents" }));
    expect(await screen.findByRole("dialog", { name: "Team hired" })).toBeInTheDocument();
    expect(screen.getByText("Hired 3. They are in the Agents list.")).toBeInTheDocument();
    expect(creates()).toEqual([
      ["bots", "create", "--template", "cio", "--harness", "claude", "--model", "claude-opus-5-5"],
      ["bots", "create", "--template", "quant-researcher", "--harness", "claude", "--model", "claude-opus-5-5"],
      ["bots", "create", "--template", "risk-manager", "--harness", "codex"],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Open the team" }));
    expect(await screen.findByRole("table", { name: "Agents" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Build your team" })).toBeNull();
  });

  it("says Hiring... on the cards of the roles that are still being hired", async () => {
    let finish: (answer: Envelope) => void = () => undefined;
    renderTeam({ create: (argv) => (argv.includes("quant-researcher") ? new Promise<Envelope>((resolve) => (finish = resolve)) : undefined) });
    fireEvent.click(await screen.findByRole("button", { name: "Hire the whole team" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Hire 3 agents" })).getByRole("button", { name: "Hire 3 agents" }));
    await waitFor(() => expect(creates()).toHaveLength(2));
    // The CIO is hired; the researcher and the risk manager are not yet.
    await waitFor(() => expect(screen.getAllByText("Hiring...").length).toBe(2));
    finish(fail("BOT_INVALID", "The template store is busy."));
    await waitFor(() => expect(screen.queryByText("Hiring...")).toBeNull());
  });

  it("Pick one: the picked cards are hired with Hire 2", async () => {
    renderTeam();
    fireEvent.click(await screen.findByRole("button", { name: "Pick one" }));
    fireEvent.click(await screen.findByRole("button", { name: /CIO/, pressed: false }));
    fireEvent.click(screen.getByRole("button", { name: /Risk Manager/, pressed: false }));
    const bar = await screen.findByRole("toolbar", { name: "Selected rows" });
    fireEvent.click(within(bar).getByRole("button", { name: "Hire 2" }));
    const dialog = await screen.findByRole("dialog", { name: "Hire 2 agents" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Hire 2 agents" }));
    await screen.findByRole("dialog", { name: "Team hired" });
    expect(creates().map((argv) => argv[3])).toEqual(["cio", "risk-manager"]);
  });

  it("keeps the hired on a refusal and tries again only the ones that failed", async () => {
    let refuse = true;
    renderTeam({ create: (argv) => (refuse && argv.includes("quant-researcher") ? fail("BOT_INVALID", "The template store is busy.") : undefined) });
    fireEvent.click(await screen.findByRole("button", { name: "Hire the whole team" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Hire 3 agents" })).getByRole("button", { name: "Hire 3 agents" }));
    const dialog = await screen.findByRole("dialog", { name: "Not everyone was hired" });
    expect(within(dialog).getByText("Hired 2, 1 failed")).toBeInTheDocument();
    expect(within(dialog).getByText(/The template store is busy\./)).toBeInTheDocument();
    expect(within(dialog).getAllByText("Failed")).toHaveLength(1);
    refuse = false;
    seen.length = 0;
    fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("dialog", { name: "Team hired" })).toBeInTheDocument();
    expect(screen.getByText("Hired 3. They are in the Agents list.")).toBeInTheDocument();
    expect(creates().map((argv) => argv[3])).toEqual(["quant-researcher"]);
  });

  it("says why when no agent could be hired", async () => {
    renderTeam({ create: () => fail("INTERNAL", "The PC ran out of disk.") });
    fireEvent.click(await screen.findByRole("button", { name: "Hire the whole team" }));
    fireEvent.click(within(await screen.findByRole("dialog", { name: "Hire 3 agents" })).getByRole("button", { name: "Hire 3 agents" }));
    const dialog = await screen.findByRole("dialog", { name: "Not everyone was hired" });
    expect(within(dialog).getByText("No agent could be hired")).toBeInTheDocument();
    expect(within(dialog).getByText("The PC ran out of disk.")).toBeInTheDocument();
    const close = within(dialog).getAllByRole("button", { name: "Close" });
    fireEvent.click(close.at(-1)!);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("starts a blank agent from the link", async () => {
    renderTeam();
    fireEvent.click(await screen.findByRole("button", { name: "Start with a blank agent" }));
    const dialog = await screen.findByRole("dialog", { name: "New agent" });
    expect(within(dialog).getByRole("textbox", { name: "Name" })).toHaveValue("");
  });

  it("is reached again from Hire from templates once there is a team, without the roles already hired", async () => {
    renderTeam({ bots: () => [FATHER, { ...FIXTURE_BOT_ANALYST, template: "cio", replying: false, paused: false, last_spoke_at: null }] });
    fireEvent.click(await screen.findByRole("button", { name: "Hire from templates" }));
    expect(await screen.findByRole("heading", { name: "Hire from templates" })).toBeInTheDocument();
    expect(await screen.findByText("Quant Researcher")).toBeInTheDocument();
    expect(screen.queryByText("CIO")).toBeNull();
    expect(screen.getByRole("heading", { name: "Your team" })).toBeInTheDocument();
  });
});

describe("the hire as commands", () => {
  it("sends only what is set", () => {
    expect(createArgv({ name: " ", description: "", harness: null, model: null, template: "cio" })).toEqual(["bots", "create", "--template", "cio"]);
  });

  it("finds the model id by the name the picker shows, or none", () => {
    const rows = HARNESSES as unknown as Parameters<typeof modelIdOf>[0];
    expect(modelIdOf(rows, "claude", "Opus 5.5")).toBe("claude-opus-5-5");
    expect(modelIdOf(rows, "claude", "Unknown 1")).toBeNull();
    expect(modelIdOf(rows, null, "Opus 5.5")).toBeNull();
  });
});
