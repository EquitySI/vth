import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { BotProfile } from "../src/api/dock-types";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { BotConfigDialog } from "../src/components/bots/BotConfigDialog";
import { FIXTURE_BOT_ANALYST } from "./fixtures/bots";

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const fail = (code: string, message: string): Envelope => ({ ok: false, schema: "vt.error.v1", error: { code, message } }) as unknown as Envelope;

const file = (text: string, sha: string, def = false) => ({ text, bytes: new TextEncoder().encode(text).length, sha256: sha, default: def });
const PROFILE: BotProfile = {
  bot: "analyst",
  template: "quant-researcher",
  files: {
    "AGENTS.md": file("Read the runs.", "sha-agents"),
    "SOUL.md": file("Calm.", "sha-soul"),
    "MEMORY.md": file("# Memory", "sha-memory", true),
  },
  skills: [
    { name: "weekly", description: "Own skill.", source: "own", path: ".agents/skills/weekly/SKILL.md" },
    { name: "house-style", description: "From the shared folder.", source: "shared", path: ".vt/skills/house-style/SKILL.md" },
    { name: "schedules", description: "Built in.", source: "builtin", path: ".vt/skills/schedules/SKILL.md" },
  ],
};

let calls: { argv: string[]; stdin?: string }[] = [];
let conflictOn: string | null = null;

function transport(): Transport {
  return {
    async run(argv, stdin) {
      calls.push({ argv, stdin });
      const [a, b, c] = argv;
      if (a === "bots" && b === "profile") return ok(PROFILE);
      if (a === "chat" && b === "harnesses") return ok({ items: [] });
      if (a === "chat" && b === "sessions") return ok({ items: [] });
      if (a === "bots" && b === "skills" && c === "show") {
        const name = argv[argv.indexOf("--") + 2];
        return ok({ bot_id: "analyst", name, description: "d", text: `---\nname: ${name}\n---\nBody of ${name}`, bytes: 10, sha256: `sha-${name}`, updated_at: "" });
      }
      const write = (kind: string, sha: string) => {
        if (conflictOn === kind) return fail("BOT_CONFLICT", `${kind} changed`);
        return ok({ bot_id: "analyst", bytes: 1, sha256: sha, updated_at: "", text: stdin ?? "", created: true });
      };
      if (a === "bots" && b === "agent" && c === "set") return write("agent", "new-agents");
      if (a === "bots" && b === "soul" && c === "set") return write("soul", "new-soul");
      if (a === "bots" && b === "memory" && c === "set") return write("memory", "new-memory");
      if (a === "bots" && b === "skills" && (c === "set" || c === "delete")) return ok({ bot_id: "analyst", name: "x", deleted: true, created: true, sha256: "s", bytes: 1, updated_at: "", description: "" });
      if (a === "bots" && b === "edit") return ok(FIXTURE_BOT_ANALYST);
      return ok({});
    },
    stream() {
      throw new Error("no stream");
    },
  };
}

const writes = () => calls.filter((c) => ["agent", "soul", "memory", "skills", "edit"].includes(c.argv[1] ?? "") && ["set", "delete"].includes(c.argv[2] ?? "") || c.argv[1] === "edit");

function open() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <BotConfigDialog bot={FIXTURE_BOT_ANALYST} onClose={() => undefined} />
    </QueryClientProvider>,
  );
}

const tab = (name: string) => screen.getByRole("tab", { name });
const waitLoaded = () => waitFor(() => expect(screen.getByTestId("config-template")).toHaveTextContent("quant-researcher"));

beforeEach(() => {
  calls = [];
  conflictOn = null;
  setTransport(transport());
});
afterEach(() => setTransport(null));

describe("BotConfigDialog", () => {
  it("loads bots profile show and shows the template read-only", async () => {
    open();
    await waitLoaded();
    expect(calls.some((c) => c.argv.join(" ") === "bots profile show -- analyst")).toBe(true);
    fireEvent.click(tab("AGENTS.md"));
    expect(screen.getByRole("textbox", { name: "AGENTS.md" })).toHaveValue("Read the runs.");
    fireEvent.click(tab("SOUL.md"));
    expect(screen.getByRole("textbox", { name: "SOUL.md" })).toHaveValue("Calm.");
  });

  it("Save sends only the changed files, each with --if-match", async () => {
    open();
    await waitLoaded();
    fireEvent.click(tab("SOUL.md"));
    fireEvent.change(screen.getByRole("textbox", { name: "SOUL.md" }), { target: { value: "Dry and exact." } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [soul] = writes();
    expect(soul?.argv).toEqual(["bots", "soul", "set", "--if-match", "sha-soul", "--", "analyst", "-"]);
    expect(soul?.stdin).toBe("Dry and exact.");
  });

  it("MEMORY.md is written through bots memory set with its digest", async () => {
    open();
    await waitLoaded();
    fireEvent.click(tab("MEMORY.md"));
    fireEvent.change(screen.getByRole("textbox", { name: "MEMORY.md" }), { target: { value: "# Memory\n- 2026-12-02: x" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]?.argv).toEqual(["bots", "memory", "set", "--if-match", "sha-memory", "--", "analyst", "MEMORY.md", "-"]);
  });

  it("BOT_CONFLICT shows the reload banner and does not overwrite", async () => {
    conflictOn = "agent";
    open();
    await waitLoaded();
    fireEvent.click(tab("AGENTS.md"));
    fireEvent.change(screen.getByRole("textbox", { name: "AGENTS.md" }), { target: { value: "Mine." } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    const banner = await screen.findByRole("alert");
    expect(banner).toHaveTextContent("AGENTS.md changed on disk");
    // one attempt, with the digest; nothing was sent without --if-match
    expect(writes()).toHaveLength(1);
    expect(writes()[0]?.argv).toContain("--if-match");
    expect(screen.getByRole("textbox", { name: "AGENTS.md" })).toHaveValue("Mine.");
    // Overwrite is the only way to send without the digest
    conflictOn = null;
    fireEvent.click(within(banner).getByRole("button", { name: "Overwrite" }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1]?.argv).not.toContain("--if-match");
  });

  it("adds and deletes an own skill with the right argv; shared and built-in skills are read-only", async () => {
    open();
    await waitLoaded();
    fireEvent.click(tab("Skills"));
    const panel = screen.getByTestId("skills-panel");
    expect(within(panel).getByText("house-style")).toBeInTheDocument();

    // a shared skill: read-only, no delete button
    fireEvent.click(within(panel).getByText("house-style"));
    await waitFor(() => expect((within(panel).getByRole("textbox", { name: "Skill text" }) as HTMLTextAreaElement).value).toContain("Body of house-style"));
    expect(within(panel).getByRole("textbox", { name: "Skill text" })).toHaveAttribute("readonly");
    expect(within(panel).queryByRole("button", { name: "Delete skill" })).toBeNull();

    // add a new own skill, delete the existing one
    fireEvent.change(within(panel).getByRole("textbox", { name: "Skill name" }), { target: { value: "e2e-skill" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Add skill" }));
    fireEvent.click(within(panel).getByText("weekly"));
    fireEvent.click(within(panel).getByRole("button", { name: "Delete skill" }));
    expect(writes()).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toHaveLength(2));
    const set = writes().find((c) => c.argv[2] === "set");
    const del = writes().find((c) => c.argv[2] === "delete");
    expect(set?.argv).toEqual(["bots", "skills", "set", "--", "analyst", "e2e-skill", "-"]);
    expect(set?.stdin).toContain("name: e2e-skill");
    expect(del?.argv).toEqual(["bots", "skills", "delete", "--", "analyst", "weekly"]);
  });

  it("changing the name runs bots edit and nothing else", async () => {
    open();
    await waitLoaded();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Analyst Two" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0]?.argv).toEqual(["bots", "edit", "--name", "Analyst Two", "--", "analyst"]);
  });
});
