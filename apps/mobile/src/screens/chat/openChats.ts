import { AppState } from "react-native";
import type { Transport } from "../../api/transport";
import type { ChatMessageRow, ChatSession, TurnUsage } from "../../design/contract/chat";
import { sendProblem, type Reply } from "./chat";
import { createChatClient, type ChatClient } from "./client";
import { NO_FOLLOW_UPS, followUpRunner, nextOf, type FollowUp, type FollowUps, type TurnEnd } from "./composerModel";
import type { TurnReceipt } from "./format";
import { left, placed, type LocalTurn } from "./localTurns";
import type { EngineChoice } from "./modelSheet";
import { initialTurn, type StoredItem, type Turn } from "./reducer";
import { TurnFailed, sendTurn } from "./send";

// The chats of one computer that this device writes in, above the screens: what is typed, what waits and what is being
// answered. Every text leaves through the one runner of its chat, whichever screen it was written on: the open chat, the
// follow-ups, or New chat, whose first message starts the runner of the chat it made. In memory only: after a restart of the
// app, or on another computer, the lists are empty and nothing is sent again.

export interface LiveState {
  draft: string;
  /** The harness and model picked here; null: the chat's own. */
  engine: EngineChoice | null;
  follow: FollowUps;
  turns: readonly LocalTurn[];
  /** Why the next text waits: the last read said that a turn runs, or the computer did not answer it. */
  blocked: "busy" | "silent" | null;
  /** What the turns this device streamed took, by the reply's id. The computer stores no time. */
  receipts: Readonly<Record<string, TurnReceipt>>;
  /** The rows of those turns, for a computer that does not store them. */
  kept: Readonly<Record<string, readonly StoredItem[]>>;
  /** How many turns ended here: the chat is read again after each. */
  ended: number;
}

export const QUIET: LiveState = { draft: "", engine: null, follow: NO_FOLLOW_UPS, turns: [], blocked: null, receipts: {}, kept: {}, ended: 0 };

/** The text the computer is asked about before it goes: it is shown as sent. One that has to wait is shown in the list. */
export const goingOut = ({ follow, blocked }: Pick<LiveState, "follow" | "blocked">): FollowUp | null =>
  follow.asking !== null && blocked === null ? nextOf(follow) : null;

export interface LiveChat {
  state: () => LiveState;
  subscribe: (told: () => void) => () => void;
  draft: (text: string) => void;
  engine: (choice: EngineChoice) => void;
  /** Sends what is typed, or queues it behind what runs and waits. */
  send: () => void;
  /** Sends a text again that failed; nothing while another one is on its way. */
  again: (text: string) => void;
  /** Retry on a text of this device: one that may have arrived is sent as a new one, only because the person asks. */
  retry: (id: string) => void;
  stop: () => void;
  resume: () => void;
  edit: (id: string, text: string) => void;
  remove: (id: string) => void;
  sendNow: (id: string) => void;
  /** The chat was read: what its messages show now is not kept here any longer. */
  seen: (session: ChatSession, messages: readonly ChatMessageRow[]) => void;
  close: () => void;
}

/** The app is in front: nothing is asked while it is not (Spec 30 section 6.8). */
export function inFront(): Promise<void> {
  if (AppState.currentState !== "background" && AppState.currentState !== "inactive") {
    return Promise.resolve();
  }
  return new Promise((resolve) => {
    const listening = AppState.addEventListener("change", (next) => {
      if (next === "active") {
        listening.remove();
        resolve();
      }
    });
  });
}

/** Between two reads of a list that waits. */
export const PAUSE_MS = 3_000;
/** A reply that streams is drawn at most this often. */
const DRAW_MS = 80;

export interface LivePorts {
  client: () => ChatClient;
  transport: () => Transport | null;
}

/** `first` is the reply that New chat asked for: it goes on in the chat it made. */
export function liveChat(session: string, ports: LivePorts, first?: Reply): LiveChat {
  let state = QUIET;
  let made = 0;
  let known: string | null = null;
  const listeners = new Set<() => void>();
  let drawing: ReturnType<typeof setTimeout> | null = null;
  let undrawn: (() => void) | null = null;

  const set = (part: Partial<LiveState>) => {
    state = { ...state, ...part };
    listeners.forEach((told) => told());
  };
  const change = (id: string, part: Partial<LocalTurn>): LocalTurn[] => state.turns.map((local) => (local.id === id ? { ...local, ...part } : local));
  const started = (item: FollowUp, turn: Turn) => set({ turns: [...state.turns.filter((local) => local.id !== item.id), { ...item, after: known, turn, end: null }] });
  /** The first step is drawn at once, the next ones together. */
  const step = (id: string, turn: Turn) => {
    const draw = () => set({ turns: change(id, { turn }) });
    if (drawing !== null) {
      undrawn = draw;
      return;
    }
    draw();
    drawing = setTimeout(() => {
      const next = undrawn;
      drawing = null;
      undrawn = null;
      next?.();
    }, DRAW_MS);
  };
  const over = (id: string, turn: Turn, end: TurnEnd): TurnEnd => {
    undrawn = null;
    const { message, startedAt, endedAt, items = [] } = turn;
    const seconds = Math.max(0, Math.round(((endedAt ?? Date.now()) - (startedAt ?? Date.now())) / 1_000));
    set({
      turns: change(id, { turn, end }),
      ended: state.ended + 1,
      ...(message ? { receipts: { ...state.receipts, [message.id]: { seconds, usage: message.usage as TurnUsage | null } }, kept: { ...state.kept, [message.id]: items } } : {}),
    });
    return end;
  };
  const opening: FollowUp = { id: "t_0", text: first?.text ?? "" };

  const runner = followUpRunner(
    {
      busy: async () => {
        await inFront();
        try {
          const busy = await ports.client().working(session);
          set({ blocked: busy ? "busy" : null });
          return busy;
        } catch (error) {
          set({ blocked: "silent" });
          throw error;
        }
      },
      send: async (item, signal) => {
        const transport = ports.transport();
        started(item, initialTurn(session));
        const { turn, end } = transport
          ? await sendTurn(transport, session, item.text, (next) => step(item.id, next), signal, state.engine)
          : { turn: { ...initialTurn(session), phase: "failed" as const, error: "Not paired with a PC." }, end: "refused" as const };
        return over(item.id, turn, end);
      },
      later: (then) => void setTimeout(then, PAUSE_MS),
    },
    (follow) => {
      // A refusal is said until its text is sent again or taken away.
      const waits = (id: string) => follow.queue.some((entry) => entry.id === id);
      const turns = state.turns.filter((local) => local.end !== "refused" || waits(local.id));
      set({ follow, turns: turns.length === state.turns.length ? state.turns : turns, blocked: nextOf(follow) === null ? null : state.blocked });
    },
    first && {
      item: opening,
      stop: first.stop,
      end: first.result.then(
        () => over(opening.id, first.turn ?? initialTurn(session), "done"),
        (error: unknown) => (error instanceof TurnFailed ? over(opening.id, error.turn, error.end) : over(opening.id, first.turn ?? initialTurn(session), "unsure")),
      ),
    },
  );
  if (first) {
    state = { ...state, follow: runner.state(), turns: [{ ...opening, after: null, turn: first.turn ?? initialTurn(session, first.sentAt), end: null }] };
    first.follow((turn) => step(opening.id, turn));
  }

  const fresh = () => `t_${(made += 1)}`;
  const write = (text: string) => runner.act({ type: "write", id: fresh(), text });
  const again = (text: string) => {
    if (state.follow.current === null && state.follow.asking === null) {
      write(text);
    }
  };
  return {
    state: () => state,
    subscribe: (told) => {
      listeners.add(told);
      return () => void listeners.delete(told);
    },
    draft: (draft) => set({ draft }),
    engine: (engine) => set({ engine }),
    send: () => {
      const { draft } = state;
      if (sendProblem(draft) === null) {
        // Empty before anything else: a second press can come before the screen is drawn again.
        set({ draft: "" });
        write(draft);
      }
    },
    again,
    retry: (id) => {
      const local = state.turns.find((entry) => entry.id === id);
      if (local?.end === "unsure") {
        set({ turns: state.turns.filter((entry) => entry !== local) });
        runner.act({ type: "retry", id, as: fresh() });
      } else if (local?.end === "refused") {
        runner.act({ type: "sendNow", id });
      } else if (local) {
        again(local.text);
      }
    },
    stop: () => runner.act({ type: "stop" }),
    resume: () => runner.act({ type: "resume" }),
    edit: (id, text) => runner.act({ type: "edit", id, text }),
    remove: (id) => runner.act({ type: "remove", id }),
    sendNow: (id) => runner.act({ type: "sendNow", id }),
    seen: (chat, messages) => {
      known = messages[messages.length - 1]?.id ?? known;
      const { engine } = state;
      if (engine && engine.harness === chat.harness && (engine.model ?? "default") === (chat.model || "default") && engine.level === chat.reasoning) {
        set({ engine: null });
      }
      const arrived = [...placed(messages, state.turns).byQuestion.values()].filter((local) => local.end === "unsure");
      const turns = left(messages, state.turns).map((local) => (arrived.some(({ id }) => id === local.id) ? { ...local, end: "lost" as const } : local));
      if (arrived.length > 0 || turns.length < state.turns.length) {
        set({ turns });
        arrived.forEach(({ id }) => runner.act({ type: "forget", id }));
      }
    },
    close: () => {
      runner.close();
      listeners.clear();
    },
  };
}

/** The chats of one computer. */
export interface Desk {
  /** Another connection to the same computer. */
  use: (transport: Transport | null) => void;
  open: (session: string) => LiveChat;
  /** The reply of a new chat goes on in the chat it made. */
  begin: (reply: Reply) => void;
  /** The chats of this device whose reply is on its way. */
  answering: () => readonly string[];
  subscribe: (told: () => void) => () => void;
  /** The device is on another computer: nothing is asked or sent any more. */
  close: () => void;
}

export function createDesk(transport: Transport | null): Desk {
  let connection = transport;
  let client = createChatClient(transport);
  let answering: readonly string[] = [];
  const chats = new Map<string, LiveChat>();
  const listeners = new Set<() => void>();
  const ports: LivePorts = { client: () => client, transport: () => connection };

  const count = () => {
    const now = [...chats].filter(([, chat]) => chat.state().follow.current !== null).map(([id]) => id);
    if (now.join(" ") !== answering.join(" ")) {
      answering = now;
      listeners.forEach((told) => told());
    }
  };
  const add = (session: string, first?: Reply): LiveChat => {
    const chat = liveChat(session, ports, first);
    chats.set(session, chat);
    chat.subscribe(count);
    count();
    return chat;
  };
  return {
    use: (next) => {
      if (next !== connection) {
        connection = next;
        client = createChatClient(next);
      }
    },
    open: (session) => chats.get(session) ?? add(session),
    begin: (reply) => void add(reply.session, reply),
    answering: () => answering,
    subscribe: (told) => {
      listeners.add(told);
      return () => void listeners.delete(told);
    },
    close: () => {
      chats.forEach((chat) => chat.close());
      chats.clear();
      listeners.clear();
    },
  };
}
