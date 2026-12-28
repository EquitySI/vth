import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it } from "vitest";
import { type Envelope, setTransport, type Transport } from "../src/api/transport";
import { DeviceProvider } from "../src/design/primitives";
import { BotWorkspace } from "../src/pages/BotWorkspace";
import { Chat, forgetChatMemory } from "../src/pages/Chat";
import { FIXTURE_BOT_ANALYST, FIXTURE_BOT_SCOUT, FIXTURE_BOTS_LIST } from "./fixtures/bots";
import { FIXTURE_SCHEDULES_BOARD } from "./fixtures/schedules";

// QA-04 BUG-10: "Chat" on a bot page opens that bot's own Home chat, starting it on the first open, and never the chat of
// the bot that was open last.

const ok = (data: unknown): Envelope => ({ ok: true, schema: "vt.ok.v1", data });
const starts = (argv: string[], ...prefix: string[]) => prefix.every((part, index) => argv[index] === part);

const session = (id: string, bot: string, over: Record<string, unknown> = {}) => ({
  id,
  harness: "claude",
  model: "sonnet",
  reasoning: null,
  conversation_id: null,
  title: "Home",
  created_at: "2026-11-23T01:00:00Z",
  updated_at: "2026-11-23T01:30:00Z",
  message_count: 0,
  bot_id: bot,
  schedule_id: null,
  home: true,
  home_until: null,
  ...over,
});

// Analyst already chats (its Home is the chat that was open last); Scout is new and has no chat at all.
const stored: Record<string, ReturnType<typeof session>> = { analyst: session("s_analyst_home", "analyst", { message_count: 4 }) };
const seen: string[][] = [];

function transport(): Transport {
  return {
    async run(argv) {
      seen.push(argv);
      const bot = argv[argv.indexOf("--bot") + 1] ?? "";
      if (starts(argv, "bots", "list")) return ok(FIXTURE_BOTS_LIST);
      if (starts(argv, "bots", "show")) return ok(FIXTURE_BOTS_LIST.items.find((one) => one.id === argv.at(-1)) ?? FIXTURE_BOT_ANALYST);
      if (starts(argv, "chat", "sessions", "home")) {
        stored[bot] ??= session(`s_${bot}_home`, bot);
        return ok({ session: stored[bot], created: true });
      }
      if (starts(argv, "chat", "sessions", "list")) {
        const mine = argv.includes("--bot") ? (stored[bot] ? [stored[bot]] : []) : Object.values(stored);
        return ok({ items: mine, total: mine.length });
      }
      if (starts(argv, "chat", "sessions", "show")) {
        const found = Object.values(stored).find((one) => one.id === argv.at(-1));
        return ok({ session: found, messages: [] });
      }
      if (starts(argv, "chat", "harnesses")) return ok({ items: [] });
      if (starts(argv, "bots", "schedules", "board")) return ok(FIXTURE_SCHEDULES_BOARD);
      if (starts(argv, "bots", "profile", "show")) {
        return ok({ bot, template: null, files: {}, skills: [] });
      }
      return ok({ items: [], total: 0 });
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

function renderAt(initial: string) {
  setTransport(transport());
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
        <MemoryRouter initialEntries={[initial]}>
          <Routes>
            <Route path="/agents/:id" element={<BotWorkspace />} />
            <Route path="/chat" element={<Chat />} />
          </Routes>
          <Probe />
        </MemoryRouter>
      </DeviceProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  forgetChatMemory();
  setTransport(null);
  seen.length = 0;
  delete stored["scout"];
});

describe("Chat on a bot page", () => {
  it("opens the Home chat of a bot that has none, starting it, and the composer names that bot", async () => {
    renderAt("/agents/scout");
    await screen.findByRole("heading", { name: FIXTURE_BOT_SCOUT.name });
    fireEvent.click(await screen.findByRole("button", { name: `Chat with ${FIXTURE_BOT_SCOUT.name}` }));

    expect(await screen.findByRole("textbox", { name: "Message" })).toHaveAttribute("placeholder", `Ask ${FIXTURE_BOT_SCOUT.name}, @ to mention agents or files`);
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/chat?session=s_scout_home"));
    expect(seen).toContainEqual(["chat", "sessions", "home", "--bot", "scout"]);
  });

  it("opens /chat?bot= on that bot's Home chat, never on the chat of the bot that was open last", async () => {
    renderAt("/chat?bot=scout");
    expect(await screen.findByPlaceholderText("Ask Scout, @ to mention agents or files")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("Ask Analyst")).not.toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent("/chat?session=s_scout_home");
  });

  it("keeps the page attached when the chat opens from a bot with a Home chat", async () => {
    renderAt("/chat?bot=analyst&context=%2Fresearch%2Fruns");
    await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/chat?session=s_analyst_home&context=%2Fresearch%2Fruns"));
  });
});
