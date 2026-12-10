import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { type CliEvent, type Envelope, setTransport, type Transport } from "../src/api/transport";
import { BotChatPane } from "../src/components/bots/BotChatPane";
import { openOptions, pickValue, selectControl } from "../src/design/primitives/testing";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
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
  forgetChatMemory();
  seenRuns.length = 0;
  seenStreams.length = 0;
  setTransport(null);
});

describe("Bot chat & Chat page bot select (BOT-11)", () => {
  describe("BotChatPane", () => {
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
            <BotChatPane bot={FIXTURE_BOT_ANALYST} />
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

    it("sends new bot chat argv: ['chat', 'send', '--new', '--bot', bot, '--', 'new', prompt]", async () => {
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

    it("sends existing session argv: ['chat', 'send', '--', sessionId, prompt] without --bot", async () => {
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
        "--",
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

  describe("Chat page bot select & session groups", () => {
    const AGY = { name: "agy", display_name: "Antigravity", status: "ready", detected: true, path: "/bin/agy", version: "1.0", enabled: true, default_model: "gemini", extra_args: [] };
    const sessionOf = (id: string, over: Record<string, unknown> = {}) => ({
      id,
      harness: "agy",
      model: "m1",
      conversation_id: null,
      title: id,
      created_at: "2026-11-22T05:00:00Z",
      updated_at: "2026-11-22T05:05:00Z",
      message_count: 1,
      bot_id: null,
      schedule_id: null,
      home: false,
      ...over,
    });

    function chatBackend(listed: unknown[], extra: Partial<FakeTransportOptions> = {}) {
      const sessions = [...listed];
      return makeTransport({
        runHandler: (argv) => {
          if (argv[0] === "bots" && argv[1] === "list") return { ok: true, schema: "vt.bots.list.v1", data: FIXTURE_BOTS_LIST };
          if (argv[0] === "chat" && argv[1] === "harnesses") return { ok: true, schema: "vt.chat.harnesses.v1", data: { items: [AGY] } };
          if (argv[0] === "chat" && argv[1] === "models") {
            return { ok: true, schema: "vt.chat.models.v1", data: { harness: "agy", items: [{ id: "m1", name: "Model 1", is_default: true }] } };
          }
          if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "list") return { ok: true, schema: "vt.chat.sessions.list.v1", data: { items: sessions } };
          if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "show") {
            return { ok: true, schema: "vt.chat.sessions.show.v1", data: { session: sessions.find((one) => (one as { id: string }).id === argv[3]), messages: [] } };
          }
          if (argv[0] === "chat" && argv[1] === "sessions" && argv[2] === "new") {
            const bot = argv.includes("--bot") ? argv[argv.indexOf("--bot") + 1] : null;
            const made = sessionOf(`s_new_${seenRuns.filter((one) => one.argv[2] === "new").length}`, { bot_id: bot, title: "New chat", message_count: 0 });
            sessions.unshift(made);
            return { ok: true, schema: "vt.chat.sessions.new.v1", data: made };
          }
          return { ok: true, schema: "vt.ok.v1", data: {} };
        },
        ...extra,
      });
    }

    function renderChat(at = "/chat") {
      return render(
        <QueryClientProvider client={createTestQueryClient()}>
          <MemoryRouter initialEntries={[at]}>
            <Chat />
          </MemoryRouter>
        </QueryClientProvider>,
      );
    }

    it("the bot select of New chat lists 'No bot (plain chat)' first, then the bots, and a bot that is off cannot be picked", async () => {
      setTransport(chatBackend([]));
      renderChat();
      fireEvent.click(await screen.findByRole("button", { name: "New chat" }));
      const options = openOptions("Bot", await screen.findByRole("dialog"));
      expect(options.map((option) => option.getAttribute("data-value"))).toEqual(["", "father", "analyst", "scout", "helper"]);
      expect(options[0]).toHaveTextContent("No bot (plain chat)");
      expect(options[1]).toHaveTextContent("Father");
      expect(options[4]).toHaveAttribute("aria-disabled", "true");
    });

    it("New chat with a bot starts it with --bot, and with no bot starts it with the harness, then the message goes to that session", async () => {
      setTransport(chatBackend([sessionOf("s_old")], { streamEvents: [{ event: "delta", text: "done" }], streamResult: { ok: true, schema: "vt.chat.send.v1", data: { message: { id: "m_r", role: "assistant", content: "done", created_at: "2026-11-22T05:06:00Z" } } } }));
      renderChat("/chat?session=s_old");
      await screen.findByRole("textbox", { name: "Message" });

      // 1. A chat with the chief of staff
      fireEvent.click(screen.getByRole("button", { name: "New chat" }));
      const dialog = await screen.findByRole("dialog");
      pickValue("Bot", "father", dialog);
      fireEvent.click(within(dialog).getByRole("button", { name: "Start chat" }));
      await waitFor(() => expect(seenRuns.map((one) => one.argv)).toContainEqual(["chat", "sessions", "new", "--bot", "father"]));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      // The new chat is open once the address has moved and its messages are read.
      await waitFor(() => expect(selectControl("Chat")).toHaveTextContent("New chat"));
      await waitFor(() => expect(screen.queryByLabelText("Loading the messages")).toBeNull());
      fireEvent.change(await screen.findByRole("textbox", { name: "Message" }), { target: { value: "father question" } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      await waitFor(() => expect(seenStreams.length).toBe(1));
      expect(seenStreams[0]).toEqual(["chat", "send", "--", "s_new_1", "father question"]);

      // 2. A plain chat
      await waitFor(() => expect(screen.getByRole("button", { name: "New chat" })).toBeEnabled());
      fireEvent.click(screen.getByRole("button", { name: "New chat" }));
      const second = await screen.findByRole("dialog");
      pickValue("Bot", "", second);
      await waitFor(() => expect(within(second).getByRole("button", { name: "Start chat" })).toBeEnabled());
      fireEvent.click(within(second).getByRole("button", { name: "Start chat" }));
      await waitFor(() => expect(seenRuns.map((one) => one.argv)).toContainEqual(["chat", "sessions", "new", "--harness", "agy"]));
      // No bot: no --bot on the command that starts the chat
      expect(seenRuns.map((one) => one.argv).filter((argv) => argv[2] === "new")[1]).not.toContain("--bot");
    });

    it("groups the chats by bot in the dropdown: a known bot by its name, a deleted one by its id, plain chats last", async () => {
      setTransport(
        chatBackend([
          sessionOf("s_analyst_1", { title: "Analyst Chat", bot_id: "analyst", updated_at: "2026-11-22T05:05:00Z" }),
          sessionOf("s_deleted_2", { title: "Old Chat", bot_id: "deleted_legacy_bot", updated_at: "2026-11-22T04:05:00Z" }),
          sessionOf("s_plain_3", { title: "Plain Chat", updated_at: "2026-11-22T03:05:00Z" }),
        ]),
      );
      renderChat();
      expect(await screen.findByRole("heading", { level: 1, name: "Analyst" })).toBeInTheDocument();
      const options = openOptions("Chat");
      expect(options.map((option) => option.getAttribute("data-value"))).toEqual(["s_analyst_1", "s_deleted_2", "s_plain_3"]);
      const list = document.getElementById(selectControl("Chat").getAttribute("aria-controls") ?? "") as HTMLElement;
      expect(within(list).getByText("Analyst")).toBeInTheDocument();
      expect(within(list).getByText("deleted_legacy_bot")).toBeInTheDocument();
      expect(within(list).getByText("Plain chats")).toBeInTheDocument();
    });
  });
});
