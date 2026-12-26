import type { CliEvent } from "../../api/transport";
import type { ChatMessage } from "../../api/types";
import { RemoteError } from "../../api/errors";

/** One row of a turn as `chat send` streams it and `chat sessions show` returns it (Spec 29 section 5.4): a thought, a tool
 * call, a message to another agent, a notice. The id is the row's place in its turn ("1", "2"...), so the rows of a
 * session are told apart by `message_id` too. */
export interface StoredItem {
  id: string;
  kind: "reasoning" | "tool" | "agent" | "notice";
  at: string;
  /** The question of the turn; absent while the turn streams. */
  message_id?: string | undefined;
  text?: string | undefined;
  name?: string | undefined;
  output?: string | undefined;
  reply?: string | undefined;
  state?: string | undefined;
}

export type TurnPhase = "sending" | "streaming" | "done" | "failed" | "cancelled";

export interface Turn {
  phase: TurnPhase;
  callId: string | null;
  sessionId: string | null;
  text: string;
  message: ChatMessage | null;
  error: string | null;
  /** When the turn was sent and when it ended (ms); `null` for the idle turn of a screen. */
  startedAt: number | null;
  endedAt: number | null;
  /** The highest `seq` of a detached call seen so far (Spec 30 section 11.4); 0 before any. */
  lastSeq?: number;
  /** The connection dropped and the phone is re-attaching to the call on the PC (section 11.5). */
  reconnecting?: boolean;
  /** The rows the turn made so far, in order; absent before the first. */
  items?: readonly StoredItem[];
}

const KINDS: ReadonlySet<unknown> = new Set(["reasoning", "tool", "agent", "notice"]);
const words = (value: unknown): string | undefined => (typeof value === "string" ? value : undefined);

/** A row the PC sent or stored, or null when it is not one. What a tool was asked (`input`: a command line, a path) is
 * left on the PC: the phone never shows it, so it does not keep it. */
export function storedOf(raw: unknown): StoredItem | null {
  if (typeof raw !== "object" || raw === null) {
    return null;
  }
  const item = raw as Record<string, unknown>;
  if (!KINDS.has(item.kind) || typeof item.id !== "string") {
    return null;
  }
  return {
    id: item.id,
    kind: item.kind as StoredItem["kind"],
    at: words(item.at) ?? "",
    message_id: words(item.message_id),
    text: words(item.text),
    name: words(item.name),
    output: words(item.output),
    reply: words(item.reply),
    state: words(item.state),
  };
}

/** The rows of `chat sessions show`: every valid one, in order. */
export function storedItems(raw: unknown): StoredItem[] {
  return Array.isArray(raw) ? raw.map(storedOf).filter((item) => item !== null) : [];
}

/** The row of an event: `reasoning`, `tool` and `agent` carry it; a notice has only its words and is numbered. */
function itemOf(event: CliEvent, count: number, now: number): StoredItem | null {
  if (event.event === "notice") {
    return typeof event.message === "string" ? { id: `notice-${count}`, kind: "notice", at: new Date(now).toISOString(), text: event.message } : null;
  }
  return event.event === "reasoning" || event.event === "tool" || event.event === "agent" ? storedOf(event.item) : null;
}

/** The rows with one more; a row the turn sent before keeps its place and takes the new fields. */
function withItem(items: readonly StoredItem[], item: StoredItem): StoredItem[] {
  const at = items.findIndex((entry) => entry.id === item.id);
  return at < 0 ? [...items, item] : items.map((entry, index) => (index === at ? item : entry));
}

/** The turn of a screen before anything was sent. */
export function idleTurn(sessionId: string | null): Turn {
  return { phase: "done", callId: null, sessionId, text: "", message: null, error: null, startedAt: null, endedAt: null };
}

export function initialTurn(sessionId: string | null, now: number = Date.now()): Turn {
  return {
    phase: "sending",
    callId: null,
    sessionId,
    text: "",
    message: null,
    error: null,
    startedAt: now,
    endedAt: null,
  };
}

export function isFinal(turn: Turn): boolean {
  return turn.phase === "done" || turn.phase === "failed" || turn.phase === "cancelled";
}

/** The next turn for one stream event; a turn that reaches a final phase gets its end time. */
export function reduce(turn: Turn, event: CliEvent, now: number = Date.now()): Turn {
  if (isFinal(turn)) {
    return turn;
  }
  const seq = typeof event.seq === "number" ? event.seq : null;
  if (seq !== null && seq <= (turn.lastSeq ?? 0)) {
    return turn; // already applied before the connection dropped
  }
  const stepped = step(turn, event, now);
  const next = seq === null ? stepped : { ...stepped, lastSeq: seq, reconnecting: false };
  return isFinal(next) ? { ...next, endedAt: now } : next;
}

/** Stop pressed: the turn ends as `cancelled` and keeps its text. */
export function stopTurn(turn: Turn, now: number = Date.now()): Turn {
  return isFinal(turn) ? turn : { ...turn, phase: "cancelled", endedAt: now };
}

function step(turn: Turn, event: CliEvent, now: number): Turn {
  const items = turn.items ?? [];
  const item = itemOf(event, items.length, now);
  if (item !== null) {
    return { ...turn, phase: "streaming", items: withItem(items, item) };
  }

  if (event.event === "start") {
    const next = { ...turn };
    if (typeof event.call_id === "string") {
      next.callId = event.call_id;
    }
    if (typeof event.session === "object" && event.session !== null) {
      next.sessionId = (event.session as { id?: string }).id || next.sessionId;
      next.phase = "streaming";
    }
    return next;
  }

  if (event.event === "delta" && typeof event.text === "string") {
    return {
      ...turn,
      phase: "streaming",
      text: turn.text + event.text,
    };
  }

  if (event.event === "result" && event.ok === true) {
    const data = event.data as { message?: ChatMessage; session?: { id?: string }; items?: unknown } | undefined;
    // The result has every row again, also one that a dropped connection swallowed.
    const all = storedItems(data?.items);
    return {
      ...turn,
      ...(all.length > 0 ? { items: all } : {}),
      phase: "done",
      message: data?.message || null,
      sessionId: data?.session?.id || turn.sessionId,
    };
  }

  if (event.event === "cancelled") {
    return {
      ...turn,
      phase: "cancelled",
    };
  }

  if (event.event === "error") {
    const err = event.error as { code?: string; message?: string } | undefined;
    if (err?.code === "CANCELLED") {
      return {
        ...turn,
        phase: "cancelled",
      };
    }
    return {
      ...turn,
      phase: "failed",
      error: err?.message || (typeof event.message === "string" ? event.message : "Unknown error"),
    };
  }

  return turn;
}

/** The connection dropped while a detached call runs: keep the turn and re-attach (section 11.5). */
export function reconnectTurn(turn: Turn): Turn {
  return isFinal(turn) ? turn : { ...turn, reconnecting: true };
}

export function failTransport(turn: Turn, _error?: RemoteError, now: number = Date.now()): Turn {
  if (isFinal(turn)) {
    return turn;
  }
  return {
    ...turn,
    phase: "failed",
    error: "Connection lost. The reply may still finish on the PC; pull to refresh.",
    endedAt: now,
    reconnecting: false,
  };
}
