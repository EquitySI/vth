import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { ActivityTab } from "../src/components/bots/tabs/ActivityTab";
import { FilesTab } from "../src/components/bots/tabs/FilesTab";
import { InstructionsTab } from "../src/components/bots/tabs/InstructionsTab";
import { MemoryTab } from "../src/components/bots/tabs/MemoryTab";
import { SettingsTab } from "../src/components/bots/tabs/SettingsTab";
import { SkillsTab } from "../src/components/bots/tabs/SkillsTab";
import {
  FIXTURE_AGENT_SHOW,
  FIXTURE_AUDIT_LIST,
  FIXTURE_BOT_ANALYST,
  FIXTURE_DEPARTMENTS_LIST,
  FIXTURE_FATHER,
  FIXTURE_SKILLS_LIST,
} from "./fixtures/bots";

function createTestQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 0,
      },
    },
  });
}

const seenCalls: { argv: string[]; stdin?: string }[] = [];

function makeTransport(
  handler?: (argv: string[], stdin?: string) => Envelope | Promise<Envelope>,
): Transport {
  return {
    async run(argv, stdin) {
      seenCalls.push({ argv, stdin });
      if (handler) {
        return handler(argv, stdin);
      }
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream() {
      throw new Error("stream not implemented for fake");
    },
  };
}

afterEach(() => {
  seenCalls.length = 0;
  setTransport(null);
});

describe("Bot workspace tabs", () => {
  describe("InstructionsTab", () => {
    it("renders from fixtures, shows byte counter, and Save sends --if-match", async () => {
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "bots" && argv[1] === "agent" && argv[2] === "show") {
            return { ok: true, schema: "vt.bots.agent.show.v1", data: FIXTURE_AGENT_SHOW };
          }
          if (argv[0] === "bots" && argv[1] === "agent" && argv[2] === "set") {
            return {
              ok: true,
              schema: "vt.bots.agent.set.v1",
              data: {
                bot_id: "analyst",
                bytes: 40,
                sha256: "newhash123456",
                updated_at: "2026-11-22T05:05:00Z",
              },
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <InstructionsTab bot={FIXTURE_BOT_ANALYST} />
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("textbox", { name: "AGENT.md instructions" })).toBeInTheDocument();
      });

      const textarea = screen.getByRole("textbox", { name: "AGENT.md instructions" });
      expect(textarea).toHaveValue(FIXTURE_AGENT_SHOW.text);

      // Check byte counter: FIXTURE_AGENT_SHOW text length is 34 bytes
      expect(screen.getByText("34 / 65 536 bytes")).toBeInTheDocument();

      // Edit instructions
      fireEvent.change(textarea, { target: { value: "# Analyst instructions\nReads runs and reports." } });

      // Save button should be enabled
      const saveBtn = screen.getByRole("button", { name: "Save" });
      expect(saveBtn).not.toBeDisabled();
      fireEvent.click(saveBtn);

      await waitFor(() => {
        const setCall = seenCalls.find((c) => c.argv[0] === "bots" && c.argv[1] === "agent" && c.argv[2] === "set");
        expect(setCall).toBeDefined();
        expect(setCall?.argv).toContain("--if-match");
        expect(setCall?.argv).toContain(FIXTURE_AGENT_SHOW.sha256);
        expect(setCall?.stdin).toBe("# Analyst instructions\nReads runs and reports.");
      });
    });

    it("displays conflict banner on BOT_CONFLICT and Overwrite saves without --if-match", async () => {
      let failWithConflict = true;
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "bots" && argv[1] === "agent" && argv[2] === "show") {
            return { ok: true, schema: "vt.bots.agent.show.v1", data: FIXTURE_AGENT_SHOW };
          }
          if (argv[0] === "bots" && argv[1] === "agent" && argv[2] === "set") {
            if (failWithConflict && argv.includes("--if-match")) {
              failWithConflict = false;
              return {
                ok: false,
                schema: "vt.error.v1",
                error: {
                  code: "BOT_CONFLICT",
                  message: "AGENT.md changed since you read it",
                  details: { current: "otherhash" },
                },
              };
            }
            return {
              ok: true,
              schema: "vt.bots.agent.set.v1",
              data: {
                bot_id: "analyst",
                bytes: 40,
                sha256: "otherhash",
                updated_at: "2026-11-22T05:06:00Z",
              },
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <InstructionsTab bot={FIXTURE_BOT_ANALYST} />
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("textbox", { name: "AGENT.md instructions" })).toBeInTheDocument();
      });

      const textarea = screen.getByRole("textbox", { name: "AGENT.md instructions" });
      fireEvent.change(textarea, { target: { value: "Conflicting text edit" } });

      const saveBtn = screen.getByRole("button", { name: "Save" });
      fireEvent.click(saveBtn);

      // Conflict banner should appear
      await waitFor(() => {
        expect(
          screen.getByText("AGENT.md changed since you opened it (maybe the bot edited it). Reload or overwrite."),
        ).toBeInTheDocument();
      });

      // Click Overwrite
      const overwriteBtn = screen.getByRole("button", { name: "Overwrite" });
      fireEvent.click(overwriteBtn);

      await waitFor(() => {
        const overwriteCall = seenCalls
          .filter((c) => c.argv[0] === "bots" && c.argv[1] === "agent" && c.argv[2] === "set")
          .pop();
        expect(overwriteCall).toBeDefined();
        expect(overwriteCall?.argv).not.toContain("--if-match");
        expect(overwriteCall?.stdin).toBe("Conflicting text edit");
      });
    });
  });

  describe("SkillsTab", () => {
    it("renders from fixtures, Save sends --if-match, and handles conflict", async () => {
      let failConflict = true;
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "bots" && argv[1] === "skills" && argv[2] === "list") {
            return { ok: true, schema: "vt.bots.skills.list.v1", data: FIXTURE_SKILLS_LIST };
          }
          if (argv[0] === "bots" && argv[1] === "skills" && argv[2] === "show") {
            return {
              ok: true,
              schema: "vt.bots.skills.show.v1",
              data: {
                bot_id: "analyst",
                name: "weekly-report",
                description: "Write the weekly report",
                text: "# Weekly report\n1. Run pbt",
                bytes: 25,
                sha256: "skillsha123",
                updated_at: "2026-11-22T05:00:00Z",
              },
            };
          }
          if (argv[0] === "bots" && argv[1] === "skills" && argv[2] === "set") {
            if (failConflict && argv.includes("--if-match")) {
              failConflict = false;
              return {
                ok: false,
                schema: "vt.error.v1",
                error: {
                  code: "BOT_CONFLICT",
                  message: "SKILL.md changed",
                  details: {},
                },
              };
            }
            return {
              ok: true,
              schema: "vt.bots.skills.set.v1",
              data: {
                bot_id: "analyst",
                name: "weekly-report",
                description: "Updated description",
                bytes: 30,
                sha256: "newskillsha",
                updated_at: "2026-11-22T05:10:00Z",
                created: false,
              },
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <SkillsTab bot={FIXTURE_BOT_ANALYST} />
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByText("weekly-report")).toBeInTheDocument();
      });

      const skillEditor = await screen.findByRole("textbox", { name: "SKILL.md editor" });
      expect(skillEditor).toHaveValue("# Weekly report\n1. Run pbt");

      // Edit and save
      fireEvent.change(skillEditor, { target: { value: "# Weekly report\n2. Modified" } });
      const saveBtn = screen.getByRole("button", { name: "Save" });
      fireEvent.click(saveBtn);

      // Verify conflict banner
      await waitFor(() => {
        expect(
          screen.getByText("SKILL.md changed since you opened it (maybe the bot edited it). Reload or overwrite."),
        ).toBeInTheDocument();
      });

      // Click Overwrite
      const overwriteBtn = screen.getByRole("button", { name: "Overwrite" });
      fireEvent.click(overwriteBtn);

      await waitFor(() => {
        const setCall = seenCalls
          .filter((c) => c.argv[0] === "bots" && c.argv[1] === "skills" && c.argv[2] === "set")
          .pop();
        expect(setCall).toBeDefined();
        expect(setCall?.argv).not.toContain("--if-match");
      });
    });
  });

  describe("MemoryTab", () => {
    it("renders from fixtures with MEMORY.md first, used of 1 MiB bar, and MEMORY.md has no Delete", async () => {
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "bots" && argv[1] === "memory" && argv[2] === "list") {
            return {
              ok: true,
              schema: "vt.bots.memory.list.v1",
              data: {
                bot_id: "analyst",
                items: [
                  {
                    file: "notes.md",
                    bytes: 100,
                    sha256: "notessha",
                    updated_at: "2026-11-22T05:00:00Z",
                  },
                  {
                    file: "MEMORY.md",
                    bytes: 18,
                    sha256: "memorysha",
                    updated_at: "2026-11-22T05:00:00Z",
                  },
                ],
                total_bytes: 118,
                limit_bytes: 1048576,
                over_limit: false,
              },
            };
          }
          if (argv[0] === "bots" && argv[1] === "memory" && argv[2] === "show") {
            const file = argv[4] ?? "MEMORY.md";
            return {
              ok: true,
              schema: "vt.bots.memory.show.v1",
              data: {
                bot_id: "analyst",
                file,
                text: `# ${file}\nInitial text`,
                bytes: 20,
                sha256: "sha_" + file,
                updated_at: "2026-11-22T05:00:00Z",
              },
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryTab bot={FIXTURE_BOT_ANALYST} />
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByText("MEMORY.md")).toBeInTheDocument();
      });

      // Check "used of 1 MiB" bar text
      expect(screen.getByText(/used of 1 MiB/)).toBeInTheDocument();

      // Ensure MEMORY.md is active and has NO Delete button
      expect(screen.getByRole("heading", { name: "memory/MEMORY.md" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /delete/i })).not.toBeInTheDocument();

      // Switch to notes.md
      const notesBtn = screen.getByText("notes.md");
      fireEvent.click(notesBtn);

      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "memory/notes.md" })).toBeInTheDocument();
      });

      // notes.md should have a Delete button!
      expect(screen.getByRole("button", { name: /delete/i })).toBeInTheDocument();
    });
  });

  describe("FilesTab", () => {
    it("renders from fixtures, shows breadcrumbs, files table, and download action", async () => {
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "bots" && argv[1] === "files" && argv[2] === "list") {
            return {
              ok: true,
              schema: "vt.bots.files.list.v1",
              data: {
                bot_id: "analyst",
                path: "",
                items: [
                  {
                    name: "reports",
                    path: "reports",
                    type: "dir",
                    bytes: null,
                    updated_at: "2026-11-22T05:00:00Z",
                  },
                  {
                    name: "notes.txt",
                    path: "notes.txt",
                    type: "file",
                    bytes: 42,
                    updated_at: "2026-11-22T05:00:00Z",
                  },
                  {
                    name: "link_file",
                    path: "link_file",
                    type: "symlink",
                    bytes: 10,
                    updated_at: "2026-11-22T05:00:00Z",
                  },
                ],
                total_bytes: 52,
                limit_bytes: 209715200,
              },
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <FilesTab bot={FIXTURE_BOT_ANALYST} />
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByText("notes.txt")).toBeInTheDocument();
      });

      // Breadcrumbs: files/
      expect(screen.getByText("files/")).toBeInTheDocument();

      // Folder and link
      expect(screen.getByText("reports")).toBeInTheDocument();
      expect(screen.getByText("link_file")).toBeInTheDocument();
      expect(screen.getByText("link")).toBeInTheDocument(); // link badge

      // Download button exists for notes.txt
      expect(screen.getByRole("button", { name: "Download notes.txt" })).toBeInTheDocument();
    });
  });

  describe("SettingsTab and Father restrictions", () => {
    it("renders normal bot settings with all options, hint, and Delete button", async () => {
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "chat" && argv[1] === "harnesses") {
            return {
              ok: true,
              schema: "vt.chat.harnesses.v1",
              data: {
                items: [
                  {
                    name: "claude",
                    display_name: "Claude Code",
                    status: "ready",
                    detected: true,
                    path: "/bin/claude",
                    version: "1.0",
                    enabled: true,
                    default_model: "sonnet",
                    extra_args: [],
                  },
                ],
              },
            };
          }
          if (argv[0] === "chat" && argv[1] === "models") {
            return {
              ok: true,
              schema: "vt.chat.models.v1",
              data: {
                harness: "claude",
                items: [{ id: "sonnet", name: "Claude Sonnet", is_default: true }],
                source: "static",
              },
            };
          }
          if (argv[0] === "chat" && argv[1] === "reasoning") {
            return {
              ok: true,
              schema: "vt.chat.reasoning.v1",
              data: {
                harness: "claude",
                items: [],
                source: "static",
              },
            };
          }
          if (argv[0] === "departments" && argv[1] === "list") {
            return {
              ok: true,
              schema: "vt.departments.list.v1",
              data: FIXTURE_DEPARTMENTS_LIST,
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <SettingsTab bot={FIXTURE_BOT_ANALYST} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByDisplayValue("Analyst")).toBeInTheDocument();
      });

      // Sandbox hint text of 10.6 is exact
      expect(
        screen.getByText(
          "Extra arguments go to the harness after its own. Use them for the harness's permission or sandbox flags so the agent can only write in the bot's folder; see the harness's --help. Never put keys or passwords here.",
        ),
      ).toBeInTheDocument();

      // Enabled switch exists
      expect(screen.getByLabelText("Enabled")).toBeInTheDocument();

      // Delete bot button exists in danger zone
      expect(screen.getByRole("button", { name: "Delete bot…" })).toBeInTheDocument();
    });

    it("shows extra arguments read-only with the command to copy, and can only remove them", async () => {
      const writeText = vi.fn().mockResolvedValue(undefined);
      Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "chat") {
            return { ok: true, schema: "vt.chat.list.v1", data: { harness: "claude", items: [], source: "static" } };
          }
          if (argv[0] === "departments") {
            return { ok: true, schema: "vt.departments.list.v1", data: FIXTURE_DEPARTMENTS_LIST };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );
      const bot = { ...FIXTURE_BOT_ANALYST, harness: { ...FIXTURE_BOT_ANALYST.harness, extra_args: ["--keep-me"] } };
      render(
        <QueryClientProvider client={createTestQueryClient()}>
          <MemoryRouter>
            <SettingsTab bot={bot} />
          </MemoryRouter>
        </QueryClientProvider>,
      );
      await waitFor(() => expect(screen.getByDisplayValue("Analyst")).toBeInTheDocument());

      expect(screen.getByLabelText("Extra arguments")).toHaveTextContent("--keep-me");
      expect(screen.queryByDisplayValue("--keep-me")).not.toBeInTheDocument();
      const command = "vth bots edit analyst --arg FLAG";
      fireEvent.click(screen.getByRole("button", { name: `Copy ${command}` }));
      await waitFor(() => expect(writeText).toHaveBeenCalledWith(command));

      fireEvent.click(screen.getByLabelText("Remove all extra arguments when saving"));
      fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
      await waitFor(() => expect(seenCalls.some((c) => c.argv[1] === "edit")).toBe(true));
      const edits = seenCalls.filter((c) => c.argv[0] === "bots" && c.argv[1] === "edit");
      expect(edits.map((c) => c.argv.includes("--clear-args"))).toEqual([true]);
      expect(edits.map((c) => c.argv.includes("--arg"))).toEqual([false]);
    });

    it("renders Father settings with only name and description (no Delete, Disable or Move)", async () => {
      setTransport(makeTransport());

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <SettingsTab bot={FIXTURE_FATHER} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByDisplayValue("Father")).toBeInTheDocument();
      });

      // Name and description inputs exist
      expect(screen.getByDisplayValue("Father")).toBeInTheDocument();
      expect(
        screen.getByDisplayValue("Manages every bot and department and can run the platform."),
      ).toBeInTheDocument();

      // Destructive actions and non-Father controls MUST NOT be present
      expect(screen.queryByLabelText("Enabled")).not.toBeInTheDocument();
      expect(screen.queryByText("Danger zone")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /delete/i })).not.toBeInTheDocument();
      expect(screen.queryByLabelText("Department")).not.toBeInTheDocument();
      expect(screen.queryByLabelText("Harness")).not.toBeInTheDocument();
      expect(screen.queryByLabelText("Extra arguments")).not.toBeInTheDocument();
    });
  });

  describe("ActivityTab (Father only)", () => {
    it("renders audit log table from fixtures", async () => {
      setTransport(
        makeTransport((argv) => {
          if (argv[0] === "bots" && argv[1] === "audit") {
            return {
              ok: true,
              schema: "vt.bots.audit.v1",
              data: FIXTURE_AUDIT_LIST,
            };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <ActivityTab bot={FIXTURE_FATHER} />
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("heading", { name: "Activity Log (1)" })).toBeInTheDocument();
      });

      // Table columns and values
      expect(screen.getByText("bots create")).toBeInTheDocument();
      expect(screen.getByText("user")).toBeInTheDocument();
      expect(screen.getByText("local")).toBeInTheDocument();
      expect(screen.getByText("analyst")).toBeInTheDocument();
      expect(screen.getByText("ok")).toBeInTheDocument();
    });
  });
});
