import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { announceOf } from "../src/screens/chat/rows";
import { storedItems, transcriptOf, type ChatItem, type ItemMessage, type StoredItem } from "../src/screens/chat/items";
import { ChatTranscript } from "../src/screens/chat/Transcript";
import { setTransport, type Envelope, type Transport } from "../src/api/transport";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
import { FIXTURE_BOTS_LIST } from "./fixtures/bots";

// FINAL-79: the cards of a hand-over between agents, in both chats.

const AT = "2026-12-20T07:00:00Z";
const AUTHOR = { id: "father", name: "Chief of Staff" };
const RECEIVER = { id: "researcher", name: "Researcher" };
const BOTS = [
  { id: "father", name: "Chief of Staff", enabled: true },
  { id: "researcher", name: "Researcher", enabled: true },
];
const FROM_CHIEF = { bot_id: "father", session_id: "s_aaaaaaaaaaaa" };

const question = (id: string, content: string, over: Partial<ItemMessage> = {}): ItemMessage => ({ id, role: "user", content, created_at: AT, ...over });
const answer = (id: string, content: string): ItemMessage => ({ id, role: "assistant", content, created_at: AT, harness: "claude", model: "sonnet" });
const handed = (fields: Record<string, unknown>): StoredItem[] => storedItems([{ id: "1", kind: "agent", at: AT, name: "researcher", message_id: "m1", text: "Check mom_demo", state: "replied", reply: "It holds up", ...fields }]);

const rowsOf = (stored: readonly StoredItem[]): ChatItem[] => transcriptOf({ messages: [question("m1", "ask the researcher"), answer("m2", "done")], stored, author: AUTHOR, bots: BOTS });
const received = (messages: readonly ItemMessage[]): ChatItem[] => transcriptOf({ messages, stored: [], author: RECEIVER, bots: BOTS });

function show(items: readonly ChatItem[], onNavigate?: (address: string) => void): void {
  render(<ChatTranscript items={items} author="Researcher" now={new Date("2026-12-20T08:00:00Z")} bots={BOTS} onNavigate={onNavigate} onRetry={() => undefined} onSwitchHarness={() => undefined} />);
}

afterEach(cleanup);

describe("the card of a hand-over", () => {
  it("opens the chat the hand-over started, and its reply card the same one", () => {
    const rows = rowsOf(handed({ session_id: "s_0a1b2c3d4e5f" }));

    expect(rows[1]).toMatchObject({ direction: "outgoing", chat_url: "/chat?session=s_0a1b2c3d4e5f" });
    expect(rows[2]).toMatchObject({ direction: "incoming", chat_url: "/chat?session=s_0a1b2c3d4e5f" });
  });

  it("opens the agent when the hand-over has no chat", () => {
    const rows = rowsOf(handed({ session_id: null }));

    expect(rows[1]).toMatchObject({ chat_url: "/chat?bot=researcher" });
    expect(rows[2]).toMatchObject({ chat_url: "/chat?bot=researcher" });
  });
});

describe("the card of a question that an agent sent", () => {
  const asked = (from_agent: ItemMessage["from_agent"], over: Partial<ItemMessage> = {}) => question("m1", "Check mom_demo", { from_agent, ...over });

  it("names the sender, says the message and opens the chat it was sent from, and is not the person's bubble", () => {
    const onNavigate = vi.fn();
    show(received([asked(FROM_CHIEF), answer("m2", "It holds up")]), onNavigate);

    const card = screen.getByRole("article", { name: "Chief of Staff to Researcher, replied" });
    expect(card).toHaveAttribute("data-direction", "incoming");
    expect(within(card).getByText("Check mom_demo")).toBeInTheDocument();
    expect(screen.queryByRole("article", { name: /^You, / })).toBeNull();
    const link = within(card).getByRole("link", { name: "Open Chief of Staff's chat" });
    expect(link).toHaveAttribute("href", "/chat?session=s_aaaaaaaaaaaa");
    fireEvent.click(link);
    expect(onNavigate).toHaveBeenCalledWith("/chat?session=s_aaaaaaaaaaaa");
  });

  it("opens the sender when the chat it was sent from is gone", () => {
    show(received([asked({ bot_id: "father", session_id: null })]));

    expect(screen.getByRole("link", { name: "Open Chief of Staff's chat" })).toHaveAttribute("href", "/chat?bot=father");
  });

  it.each([
    ["was deleted", { bot_id: "gone", session_id: "s_bbbbbbbbbbbb" }],
    ["is not known, as on a question from before", { bot_id: null, session_id: null }],
  ])("says Another agent, with no way to a chat, when the sender %s", (_, from) => {
    show(received([asked(from), answer("m2", "ok")]));

    const card = screen.getByRole("article", { name: "Another agent to Researcher, replied" });
    expect(card).toHaveAttribute("data-direction", "incoming");
    expect(within(card).getByText("Another agent")).toBeInTheDocument();
    expect(within(card).getByText("Check mom_demo")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.queryByRole("article", { name: /^You, / })).toBeNull();
  });

  it("stays the person's bubble for a question of a person", () => {
    show(received([asked(null), answer("m2", "ok")]));

    expect(screen.getByRole("article", { name: /^You, / })).toHaveTextContent("Check mom_demo");
    expect(screen.queryByRole("link")).toBeNull();
  });

  it.each([
    ["read", [] as ItemMessage[]],
    ["replied", [answer("m2", "It holds up")]],
    ["failed", [answer("m2", "The reply failed. The harness stopped.")]],
  ])("says %s after the answer that follows it", (state, after) => {
    show(received([asked(FROM_CHIEF), ...after]));

    expect(screen.getByRole("article", { name: `Chief of Staff to Researcher, ${state}` })).toBeInTheDocument();
  });

  it("keeps the files of the question under the card", () => {
    const files = [{ name: "notes.csv", kind: "data", bytes: 2048, present: true }];
    show(received([asked(FROM_CHIEF, { attachments: files })]));

    const list = screen.getByRole("list", { name: "Files" });
    expect(list).toHaveTextContent("notes.csv");
    expect(list).toHaveTextContent("2 KB");
  });

  it("offers no Retry on its failed reply, as Retry would send the words of the agent as the person's", () => {
    show(received([asked(FROM_CHIEF), answer("m2", "The reply failed. The harness stopped.")]));

    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(screen.getByRole("button", { name: "Switch harness" })).toBeInTheDocument();
    cleanup();
    show(received([asked(null), answer("m2", "The reply failed. The harness stopped.")]));
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("is not announced as a reply of the other agent", () => {
    expect(announceOf(received([asked(FROM_CHIEF)]), "Researcher")).toBe("");
  });
});

describe("the Chat page of the receiving chat", () => {
  const chat = { id: "s_0a1b2c3d4e5f", harness: "claude", model: "m1", conversation_id: null, title: "Report", created_at: AT, updated_at: AT, message_count: 2, bot_id: "analyst", schedule_id: null, home: false };
  const stored = [
    { id: "m1", session_id: chat.id, role: "user", content: "Report on mom_demo", created_at: AT, from_agent: { bot_id: "father", session_id: "s_aaaaaaaaaaaa" } },
    { id: "m2", session_id: chat.id, role: "assistant", content: "Here it is", created_at: AT, harness: "claude", model: "m1", from_agent: null },
  ];
  const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
  const transport: Transport = {
    async run(argv) {
      const [a, b, c] = argv;
      if (a === "bots" && b === "list") return ok(FIXTURE_BOTS_LIST);
      if (a === "chat" && b === "sessions" && c === "list") return ok({ items: [chat] });
      if (a === "chat" && b === "sessions" && c === "show") return ok({ session: chat, messages: stored, items: [] });
      if (a === "chat" && b === "harnesses") return ok({ items: [] });
      return ok({ items: [] });
    },
    stream: () => ({ cancel: () => undefined, done: Promise.resolve(ok({})) }),
  };

  afterEach(() => {
    forgetChatMemory();
    setTransport(null);
  });

  it("keeps who sent the question and draws its card", async () => {
    setTransport(transport);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[`/chat?session=${chat.id}`]}>
          <Chat />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const card = await screen.findByRole("article", { name: "Father to Analyst, replied" });
    expect(within(card).getByRole("link", { name: "Open Father's chat" })).toHaveAttribute("href", "/chat?session=s_aaaaaaaaaaaa");
  });
});
