import { useEffect, useState } from "react";
import { act, fireEvent, screen } from "@testing-library/react-native";
import { RemoteError } from "../../../api/errors";
import type { CliEvent } from "../../../api/transport";
import type { ChatSession, ChatWork } from "../../../api/types";
import { pairedAs } from "../../../connection/__tests__/connected";
import { useConnection } from "../../../connection/provider";
import { renderIn } from "../../../design/primitives/__tests__/harness";
import { botInfo, botsPc, harness, session, withStreams } from "../../shared/__tests__/botsPc";
import type { Answer } from "../../shared/__tests__/pc";
import { FixedAppPrefs } from "../../shared/appPrefs";
import { NowProvider } from "../../shared/clock";
import { ChatScreen } from "../ChatScreen";
import type { ChatAddress } from "../newChat";
import { QUESTION, REPLY, STORED } from "./recordedTurn";

// The real screen of the chats over a paired computer that a test plays: the list, the open chat and New chat, with their
// timers, and an address that the screen itself changes. A test drives the stream of a reply event by event.

const mockPlace = { go: (_address: string): void => undefined };
jest.mock("expo-router", () => {
  const { useEffect: effect } = jest.requireActual("react");
  return { useFocusEffect: (callback: () => void | (() => void)) => effect(callback, [callback]), useRouter: jest.fn() };
});
jest.mock("../../../connection/provider", () => ({ useConnection: jest.fn() }));
jest.mock("../../app-shell/AppShell", () => ({ useOpenAddress: () => (address: string) => mockPlace.go(address), useShell: jest.fn() }));

/** The day of the recorded turn. */
export const NOW = new Date("2026-12-27T08:00:00Z");
const at = (minutes: number) => new Date(NOW.getTime() - minutes * 60_000).toISOString();

export const work = (state: ChatWork["state"], activity: ChatWork["activity"] = null): ChatWork => ({ state, activity, since: at(1), needs: null });

/** The chat that is open in most tests: the chief's, with the recorded turn in it. */
export const CHAT = session("s_1", { title: "Paper overnight", bot_id: "chief", updated_at: at(4), message_count: 2, work: null });
export const HOME = session("s_home", { title: "Home", bot_id: "chief", updated_at: at(20), message_count: 6, home: true, work: null });
export const CHATS: ChatSession[] = [
  CHAT,
  HOME,
  session("s_risk", { title: "Limits for Friday", bot_id: "risk", updated_at: at(90), work: null }),
  session("s_morning", { title: "Morning check", bot_id: "researcher", updated_at: at(60), schedule_id: "morning", work: null }),
  session("s_plain", { title: "Plain question", bot_id: null, updated_at: at(120), work: null }),
];
const AGENTS = [botInfo("chief", { name: "Chief" }), botInfo("researcher", { name: "Researcher" }), botInfo("risk", { name: "Risk watcher", enabled: false })];
const MODELS = [
  { id: "sonnet", name: "Sonnet 5.5", description: "The everyday choice", is_default: true, reasoning_levels: ["low", "medium", "high"] },
  { id: "opus", name: "Opus 5.5", description: "The deepest reasoning", is_default: false, reasoning_levels: ["low", "medium", "high"] },
];

export const messageOf = (id: string, role: "user" | "assistant", content: string, second = 0) => ({ ...(role === "user" ? QUESTION : REPLY), id, content, created_at: new Date(NOW.getTime() - 240_000 + second * 1_000).toISOString(), session_id: "s_1", usage: null });
export const TALK = [messageOf("m_1", "user", QUESTION.content), messageOf("m_2", "assistant", REPLY.content, 9)];

let device = 0;

export type Computer = ReturnType<typeof computer>;

/** One paired computer; each has an id of its own, so nothing is kept from the test before. */
export function computer(answers: Record<string, Answer> = {}) {
  device += 1;
  const pairing = { deviceId: `d_place_${device}`, deviceName: "Pixel 8", serverName: "workstation", host: "192.168.1.20", port: 8765, pairedAt: "2026-12-01T00:00:00Z" };
  let chats = CHATS;
  const stored: Partial<Record<string, { messages: unknown[]; items?: unknown[] }>> = { s_1: { messages: TALK, items: STORED } };
  const pc = botsPc({
    "bots list": { items: AGENTS, total: AGENTS.length },
    "chat sessions list": () => ({ items: chats }),
    "chat sessions show": (argv: string[]) => {
      const id = argv.at(-1) ?? "";
      const found = chats.find((entry) => entry.id === id);
      return found ? { session: found, ...(stored[id] ?? { messages: [], items: [] }) } : { ok: false, schema: "vt.error.v1", error: { code: "CHAT_NOT_FOUND", message: "There is no such chat." } };
    },
    "chat harnesses": { items: [harness("claude", { display_name: "Claude Code" }), harness("codex", { display_name: "Codex" }), harness("gemini", { display_name: "Gemini", state: "needs-login" })] },
    "chat models": (argv: string[]) => ({ harness: argv.at(-1), items: argv.at(-1) === "claude" ? MODELS : [], source: "live", note: null }),
    ...answers,
  });
  const streams = withStreams(pc);
  const gone: string[] = [];
  return {
    pc,
    streams,
    /** Where the screen went. */
    gone,
    /** The texts that went out to a chat, in order. */
    texts: () => streams.streamed().map((argv) => argv.at(-1)),
    /** The commands that changed something, but for the messages. */
    changes: () => pc.sent().filter((argv) => ["renew", "rename", "delete", "new"].includes(argv[2] ?? "")),
    /** What the list says of a chat from now on. */
    says: (id: string, part: Partial<ChatSession>) => {
      chats = chats.map((entry) => (entry.id === id ? { ...entry, ...part } : entry));
    },
    lists: (next: ChatSession[]) => {
      chats = next;
    },
    stores: (id: string, messages: unknown[], items: unknown[] = []) => {
      stored[id] = { messages, items };
    },
    /** The computer takes these commands and does not answer. */
    silent: (...commands: string[]) => {
      const answer = pc.run.getMockImplementation();
      pc.run.mockImplementation((argv: string[]) => (commands.some((words) => argv.join(" ").startsWith(words)) ? new Promise(() => undefined) : answer?.(argv)));
    },
    connect: (state: "connected" | "reconnecting" = "connected") =>
      (useConnection as jest.Mock).mockReturnValue({ state, transport: streams.transport, server: null, ...pairedAs(pairing) }),
    tell: async (...events: readonly CliEvent[]) => {
      await act(async () => events.forEach((event) => streams.emit(event)));
    },
    /** The computer ended the call that Stop cancelled. */
    cancelled: async () => {
      await act(async () => streams.fail(new RemoteError("ABORTED", "Cancelled")));
      await settle();
    },
    /** The reply ends well: the computer has the question and the answer from now on. */
    ends: async (id: string, question: string, answer: string) => {
      const before = stored[id]?.messages ?? [];
      const reply = { ...messageOf(`${id}_r${before.length}`, "assistant", answer, 30 + before.length) };
      stored[id] = { items: stored[id]?.items ?? [], messages: [...before, messageOf(`${id}_q${before.length}`, "user", question, 20 + before.length), reply] };
      await act(async () => {
        streams.emit({ event: "result", ok: true, seq: 900, data: { message: reply, session: { id } } } as never);
        streams.finish({ ok: true, schema: "vt.chat.send.v1", data: {} } as never);
      });
      await settle();
    },
  };
}

function Place({ start, gone }: { start: ChatAddress; gone: string[] }) {
  const [address, setAddress] = useState(start);
  useEffect(() => {
    mockPlace.go = (to) => {
      gone.push(to);
      setAddress(Object.fromEntries(new URL(to, "http://app").searchParams));
    };
  }, [gone]);
  return <ChatScreen address={address} />;
}

export const goTo = (address: string) => act(async () => mockPlace.go(address));

/** Opens the place at an address and lets the first reads end. */
export async function openPlace(on: Computer, address: ChatAddress = { session: "s_1" }, locale: "en" | "vi" = "en") {
  on.connect();
  const view = await renderIn(
    <NowProvider now={NOW}>
      <FixedAppPrefs part={{ newChat: { agent: null, harness: null, model: null } }}>
        <Place start={address} gone={on.gone} />
      </FixedAppPrefs>
    </NowProvider>,
    "light",
    locale,
  );
  await settle();
  return view;
}

/** Lets what was asked be answered. */
export const settle = () =>
  act(async () => {
    for (let turn = 0; turn < 20; turn += 1) {
      await Promise.resolve();
    }
  });

export const button = (name: string | RegExp) => screen.getByRole("button", { name });
export const noButton = (name: string | RegExp) => screen.queryByRole("button", { name });
const SEND = /^(Send|Gửi)$/;
export const box = () => screen.getByLabelText(/^(Message|Tin nhắn)$/);

/** Writes a text and presses Send or, while something goes first, Queue. */
export async function write(text: string, name: string | RegExp = SEND) {
  await fireEvent.changeText(box(), text);
  await fireEvent.press(button(name));
  await settle();
}

/** Time goes on, and what was asked in it is answered. */
export async function wait(ms: number) {
  await act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });
  await settle();
}

/** The time a press holds the round button. */
export const HOLD_MS = 800;

export const TURN_START = { event: "start", call_id: "c_1", seq: 1, session: { id: "s_1" } } as CliEvent;
