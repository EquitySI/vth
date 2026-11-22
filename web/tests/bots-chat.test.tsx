import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { BotChatPane } from "../src/components/bots/BotChatPane";
import { ChatTab } from "../src/components/bots/tabs/ChatTab";
import { Chat } from "../src/pages/Chat";
import {
  FIXTURE_BOT_ANALYST,
  FIXTURE_BOT_HELPER,
  FIXTURE_BOTS_LIST,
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

const seenRuns: { argv: string[]; stdin?: string }[] = [];
const seenStreams: string[][] = [];

interface FakeTransportOptions {
  runHandler?: (argv: string[], stdin?: string) => Envelope | Promise<Envelope>;
  streamEvents?: CliEvent[];
  streamResult?: Envelope;
}

function makeTransport(opts: FakeTransportOptions = {}): Transport {
  return {
    async run(argv, stdin) {
      seenRuns.push({ argv, stdin });
      if (opts.runHandler) {
        return opts.runHandler(argv, stdin);
      }
      return { ok: true, schema: "vt.ok.v1", data: {} };
    },
    stream(argv, onEvent) {
      seenStreams.push(argv);
      let cancelled = false;
      const done = (async () => {
        if (opts.streamEvents) {
          for (const ev of opts.streamEvents) {
            if (cancelled) break;
            await Promise.resolve();
            onEvent(ev);
          }
        }
        return opts.streamResult ?? { ok: true, schema: "vt.chat.send.v1", data: {} };
      })();
      return {
        done,
        cancel() {
          cancelled = true;
        },
      };
    },
  };
}

afterEach(() => {
  seenRuns.length = 0;
  seenStreams.length = 0;
  setTransport(null);
});

describe("Bot chat & Chat page bot select (BOT-11)", () => {
  describe("BotChatPane / ChatTab", () => {
    it("renders empty state 'No chats with this bot yet.' when no sessions exist", async () => {
      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [] } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <ChatTab bot={FIXTURE_BOT_ANALYST} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByText("No chats with this bot yet.")).toBeInTheDocument();
      });
      expect(screen.getByText(`Ready to chat with ${FIXTURE_BOT_ANALYST.name}`)).toBeInTheDocument();
    });

    it("disables 'New chat' and input for disabled bot", async () => {
      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [] } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <BotChatPane bot={FIXTURE_BOT_HELPER} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      const newChatBtn = screen.getByRole("button", { name: /new chat/i });
      expect(newChatBtn).toBeDisabled();
      expect(newChatBtn).toHaveAttribute("title", "This bot is disabled on the PC.");

      const textarea = screen.getByRole("textbox", { name: `Prompt for ${FIXTURE_BOT_HELPER.name}` });
      expect(textarea).toBeDisabled();
    });

    it("sends new bot chat argv: ['chat', 'send', '--ndjson', '--new', '--bot', bot, '--', 'new', prompt]", async () => {
      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [] } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
          streamEvents: [
            { event: "start", session: { id: "sess_new_1" } },
            { event: "delta", text: "Analyzing factor data..." },
          ],
          streamResult: {
            ok: true,
            schema: "vt.chat.send.v1",
            data: { session: { id: "sess_new_1" } },
          },
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <BotChatPane bot={FIXTURE_BOT_ANALYST} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("textbox", { name: `Prompt for ${FIXTURE_BOT_ANALYST.name}` })).toBeInTheDocument();
      });

      const textarea = screen.getByRole("textbox", { name: `Prompt for ${FIXTURE_BOT_ANALYST.name}` });
      fireEvent.change(textarea, { target: { value: "analyze momentum factors" } });

      const sendBtn = screen.getByRole("button", { name: /send/i });
      fireEvent.click(sendBtn);

      await waitFor(() => {
        expect(seenStreams.length).toBe(1);
      });

      expect(seenStreams[0]).toEqual([
        "chat",
        "send",
        "--ndjson",
        "--new",
        "--bot",
        "analyst",
        "--",
        "new",
        "analyze momentum factors",
      ]);

      await waitFor(() => {
        expect(screen.getByText("Analyzing factor data...")).toBeInTheDocument();
      });
    });

    it("sends existing session argv: ['chat', 'send', '--ndjson', sessionId, prompt] without --bot", async () => {
      const mockSession = {
        id: "sess_exist_99",
        harness: "claude",
        model: "sonnet",
        conversation_id: "c-99",
        title: "Weekly Analysis",
        created_at: "2026-11-22T05:00:00Z",
        updated_at: "2026-11-22T05:10:00Z",
        message_count: 2,
        bot_id: "analyst",
      };

      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              expect(argv).toContain("--bot");
              expect(argv).toContain("analyst");
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [mockSession] } };
            }
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "show") {
              return {
                ok: true,
                schema: "vt.chat.sessions.show.v1",
                data: {
                  session: mockSession,
                  messages: [
                    { id: "m1", session_id: "sess_exist_99", role: "user", content: "first question", created_at: "2026-11-22T05:01:00Z" },
                    { id: "m2", session_id: "sess_exist_99", role: "assistant", content: "first answer", created_at: "2026-11-22T05:02:00Z" },
                  ],
                },
              };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
          streamEvents: [
            { event: "delta", text: "second answer" },
          ],
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={["/bots/analyst?tab=chat&session=sess_exist_99"]}>
            <BotChatPane bot={FIXTURE_BOT_ANALYST} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByText("first question")).toBeInTheDocument();
        expect(screen.getByText("first answer")).toBeInTheDocument();
      });

      const textarea = screen.getByRole("textbox", { name: `Prompt for ${FIXTURE_BOT_ANALYST.name}` });
      fireEvent.change(textarea, { target: { value: "follow up prompt" } });

      const sendBtn = screen.getByRole("button", { name: /send/i });
      fireEvent.click(sendBtn);

      await waitFor(() => {
        expect(seenStreams.length).toBe(1);
      });

      // Existing session NEVER adds --bot
      expect(seenStreams[0]).toEqual([
        "chat",
        "send",
        "--ndjson",
        "sess_exist_99",
        "follow up prompt",
      ]);
      expect(seenStreams[0]).not.toContain("--bot");
    });

    it("displays a notice event as a warning line above the reply", async () => {
      const noticeMessage = "CLAUDE.md in bot 'analyst' was written by hand; AGENT.md is not used for this message";
      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [] } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
          streamEvents: [
            { event: "notice", message: noticeMessage },
            { event: "delta", text: "Reply with notice above it." },
          ],
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <BotChatPane bot={FIXTURE_BOT_ANALYST} />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("textbox", { name: `Prompt for ${FIXTURE_BOT_ANALYST.name}` })).toBeInTheDocument();
      });

      const textarea = screen.getByRole("textbox", { name: `Prompt for ${FIXTURE_BOT_ANALYST.name}` });
      fireEvent.change(textarea, { target: { value: "hello analyst" } });
      fireEvent.click(screen.getByRole("button", { name: /send/i }));

      // Notice line rendered with role="alert"
      await waitFor(() => {
        const alert = screen.getByRole("alert");
        expect(alert).toBeInTheDocument();
        expect(alert).toHaveTextContent(noticeMessage);
      });

      expect(screen.getByText("Reply with notice above it.")).toBeInTheDocument();
    });
  });

  describe("Chat page bot select & session chips", () => {
    it("Bot select defaults to Father and includes enabled bots and 'No bot (plain chat)'", async () => {
      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "bots" && argv[1] === "list") {
              return { ok: true, schema: "vt.bots.list.v1", data: FIXTURE_BOTS_LIST };
            }
            if (argv[0] === "chat" && argv[1] === "harnesses") {
              return {
                ok: true,
                schema: "vt.chat.harnesses.v1",
                data: {
                  items: [
                    { name: "agy", display_name: "Antigravity", status: "ready", detected: true, path: "/bin/agy", version: "1.0", enabled: true, default_model: "gemini", extra_args: [] },
                  ],
                },
              };
            }
            if (argv[0] === "chat" && argv[1] === "models") {
              return { ok: true, schema: "vt.chat.models.v1", data: { harness: "agy", items: [{ id: "m1", name: "Model 1", is_default: true }] } };
            }
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [] } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Chat />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        const select = screen.getByRole("combobox", { name: "Bot" }) as HTMLSelectElement;
        expect(select).toBeInTheDocument();
        expect(select.options.length).toBeGreaterThan(2);
      });

      const botSelect = screen.getByRole("combobox", { name: "Bot" }) as HTMLSelectElement;
      // Default option is Father
      expect(botSelect.value).toBe("father");

      // Check options in order: Father, enabled bots by name (Analyst, Scout; helper is disabled so excluded), No bot
      const options = Array.from(botSelect.options).map((o) => ({ value: o.value, text: o.text }));
      expect(options[0]).toEqual({ value: "father", text: "Chief of staff" });
      expect(options).toContainEqual({ value: "analyst", text: "Analyst" });
      expect(options).toContainEqual({ value: "scout", text: "Scout" });
      // Disabled bot helper must NOT be in the select
      expect(options.some((o) => o.value === "helper")).toBe(false);
      // Last option is "No bot (plain chat)"
      expect(options[options.length - 1]).toEqual({ value: "", text: "No bot (plain chat)" });
    });

    it("sends with Father sends --bot father, and 'No bot' sends old argv without --bot", async () => {
      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "bots" && argv[1] === "list") {
              return { ok: true, schema: "vt.bots.list.v1", data: FIXTURE_BOTS_LIST };
            }
            if (argv[0] === "chat" && argv[1] === "harnesses") {
              return {
                ok: true,
                schema: "vt.chat.harnesses.v1",
                data: {
                  items: [
                    { name: "agy", display_name: "Antigravity", status: "ready", detected: true, path: "/bin/agy", version: "1.0", enabled: true, default_model: "gemini", extra_args: [] },
                  ],
                },
              };
            }
            if (argv[0] === "chat" && argv[1] === "models") {
              return { ok: true, schema: "vt.chat.models.v1", data: { harness: "agy", items: [{ id: "m1", name: "Model 1", is_default: true }] } };
            }
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: [] } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
          streamEvents: [{ event: "delta", text: "done" }],
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Chat />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByRole("combobox", { name: "Bot" })).toBeInTheDocument();
        expect(screen.getByText("Model 1")).toBeInTheDocument();
      });

      // 1. Send with default (Father)
      const input = screen.getByPlaceholderText(/type a message/i);
      fireEvent.change(input, { target: { value: "father question" } });
      fireEvent.click(screen.getByRole("button", { name: /send/i }));

      await waitFor(() => {
        expect(seenStreams.length).toBe(1);
      });

      expect(seenStreams[0]).toEqual([
        "chat",
        "send",
        "--ndjson",
        "--new",
        "--bot",
        "father",
        "--harness",
        "agy",
        "--model",
        "m1",
        "--",
        "new",
        "father question",
      ]);

      // Click New Session to reset
      fireEvent.click(screen.getByRole("button", { name: /new session/i }));

      // 2. Select "No bot (plain chat)"
      const botSelect = screen.getByRole("combobox", { name: "Bot" });
      fireEvent.change(botSelect, { target: { value: "" } });

      fireEvent.change(screen.getByPlaceholderText(/type a message/i), { target: { value: "plain chat prompt" } });
      fireEvent.click(screen.getByRole("button", { name: /send/i }));

      await waitFor(() => {
        expect(seenStreams.length).toBe(2);
      });

      // Old argv: no --bot and no '--' positional separator
      expect(seenStreams[1]).toEqual([
        "chat",
        "send",
        "--ndjson",
        "--new",
        "--harness",
        "agy",
        "--model",
        "m1",
        "plain chat prompt",
      ]);
      expect(seenStreams[1]).not.toContain("--bot");
    });

    it("displays small session chip linking to /bots/<id>?tab=chat&session=<session>", async () => {
      const mockSessions = [
        {
          id: "s_analyst_1",
          harness: "claude",
          model: "sonnet",
          conversation_id: "c-1",
          title: "Analyst Chat",
          created_at: "2026-11-22T05:00:00Z",
          updated_at: "2026-11-22T05:05:00Z",
          message_count: 3,
          bot_id: "analyst",
        },
        {
          id: "s_deleted_2",
          harness: "claude",
          model: "haiku",
          conversation_id: "c-2",
          title: "Old Chat",
          created_at: "2026-11-22T04:00:00Z",
          updated_at: "2026-11-22T04:05:00Z",
          message_count: 1,
          bot_id: "deleted_legacy_bot",
        },
        {
          id: "s_plain_3",
          harness: "agy",
          model: "m1",
          conversation_id: "c-3",
          title: "Plain Chat",
          created_at: "2026-11-22T03:00:00Z",
          updated_at: "2026-11-22T03:05:00Z",
          message_count: 5,
          bot_id: null,
        },
      ];

      setTransport(
        makeTransport({
          runHandler: (argv) => {
            if (argv[0] === "bots" && argv[1] === "list") {
              return { ok: true, schema: "vt.bots.list.v1", data: FIXTURE_BOTS_LIST };
            }
            if (argv[0] === "chat" && argv[1] === "harnesses") {
              return {
                ok: true,
                schema: "vt.chat.harnesses.v1",
                data: {
                  items: [
                    { name: "agy", display_name: "Antigravity", status: "ready", detected: true, path: "/bin/agy", version: "1.0", enabled: true, default_model: "gemini", extra_args: [] },
                  ],
                },
              };
            }
            if (argv[0] === "chat" && argv[1] === "models") {
              return { ok: true, schema: "vt.chat.models.v1", data: { harness: "agy", items: [{ id: "m1", name: "Model 1", is_default: true }] } };
            }
            if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") {
              return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: mockSessions } };
            }
            return { ok: true, schema: "vt.ok.v1", data: {} };
          },
        }),
      );

      const qc = createTestQueryClient();
      render(
        <QueryClientProvider client={qc}>
          <MemoryRouter>
            <Chat />
          </MemoryRouter>
        </QueryClientProvider>,
      );

      await waitFor(() => {
        expect(screen.getByText("Analyst Chat")).toBeInTheDocument();
        expect(screen.getByText("Old Chat")).toBeInTheDocument();
        expect(screen.getByText("Plain Chat")).toBeInTheDocument();
      });

      // 1. Session with known bot (analyst) -> chip "Analyst" linking to /bots/analyst?tab=chat&session=s_analyst_1
      const analystChip = screen.getByRole("link", { name: "Analyst" });
      expect(analystChip).toHaveAttribute("href", "/bots/analyst?tab=chat&session=s_analyst_1");

      // 2. Session with unknown/deleted bot -> chip "deleted bot" linking to /bots/deleted_legacy_bot?tab=chat&session=s_deleted_2
      const deletedChip = screen.getByRole("link", { name: "deleted bot" });
      expect(deletedChip).toHaveAttribute("href", "/bots/deleted_legacy_bot?tab=chat&session=s_deleted_2");

      // 3. Plain session without bot_id -> no bot chip
      expect(screen.queryByRole("link", { name: "Plain Chat" })).not.toBeInTheDocument();
    });
  });
});
