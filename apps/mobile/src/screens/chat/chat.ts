import type { ErrorView } from "../../design/contract/common";
import type { ChatSearchHit, SendResult } from "../../design/contract/chat";
import type { Turn } from "./reducer";

// The open chat that is neither data nor on its way: what a message may be, the questions it asks (Rename, Delete, Renew
// Home) and the search of its sheet. What is written, sent and answered belongs to the chat, not to a screen: openChats.ts.

/** The longest message `chat send` takes (Spec 30 section 6.10.9); the counter shows from COUNTER_FROM. */
export const SEND_LIMIT = 65_536;
export const COUNTER_FROM = 60_000;
export const TITLE_LIMIT = 200;

/** A message this device sent and the reply to it. It belongs to no screen: going back to the list or to another place does
 * not end it, and the chat shows it again when it opens. */
export interface Reply {
  /** Empty until the computer has said which chat it made. */
  session: string;
  text: string;
  sentAt: number;
  /** What came so far; null before the first event. */
  turn: Turn | null;
  result: Promise<SendResult>;
  stop: () => void;
  /** Tells each step of the turn, until the answer is called. */
  follow: (onTurn: (turn: Turn) => void) => () => void;
}

export function replyTo(session: string, text: string, send: (onDelta: (soFar: string, turn: Turn) => void, signal: AbortSignal) => Promise<SendResult>): Reply {
  const controller = new AbortController();
  const listeners = new Set<(turn: Turn) => void>();
  const onDelta = (_soFar: string, turn: Turn) => {
    reply.turn = turn;
    listeners.forEach((listener) => listener(turn));
  };
  const result = send(onDelta, controller.signal);
  const reply: Reply = {
    session,
    text,
    sentAt: Date.now(),
    turn: null,
    result,
    stop: () => controller.abort(),
    follow: (listener) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
  };
  // Whoever waits for the result hears of a failure; a reply nobody waits for is no crash.
  result.catch(() => undefined);
  return reply;
}

export type SendProblem = "empty" | "too-long" | null;

export function sendProblem(text: string): SendProblem {
  if (text.trim() === "") {
    return "empty";
  }
  return text.length > SEND_LIMIT ? "too-long" : null;
}

/** The counter shows from 60 000 characters, so a person writing a long message sees the limit coming. */
export function counterShown(text: string): boolean {
  return text.length >= COUNTER_FROM;
}

// ---- the questions ----

interface Asked {
  sending: boolean;
  refusal: string | null;
}

export interface RenameForm extends Asked {
  kind: "rename";
  title: string;
  /** The title the chat has now: Save stays off until it changes. */
  current: string;
}

export interface DeleteForm extends Asked {
  kind: "delete";
  title: string;
  messages: number;
}

export interface RenewForm extends Asked {
  kind: "renew";
  /** The Home that was open when the person was asked, and its agent: another one is never renewed. */
  home: string;
  agent: { id: string; name: string };
  /** The computer may have renewed it: only its answer was lost. */
  unconfirmed: boolean;
}

export type ChatDialog = RenameForm | DeleteForm | RenewForm;

export function titleProblem(title: string): string | null {
  const text = title.trim();
  if (text === "") {
    return "Give the chat a title.";
  }
  return text.length > TITLE_LIMIT ? `Use at most ${TITLE_LIMIT} characters.` : null;
}

/** Why a command was refused, for a dialog: the message verbatim; a refused field adds what it says. */
export function refusalText(error: ErrorView): string {
  const first = error.problems[0];
  return first && first.message !== error.message ? `${error.message} ${first.message}` : error.message;
}

/** The failures after which nobody knows whether the computer did what it was asked. */
const UNCONFIRMED: ReadonlySet<string> = new Set(["NETWORK", "TIMEOUT", "ABORTED", "SERVER", "BAD_RESPONSE"]);

export const isUnconfirmed = (code: string): boolean => UNCONFIRMED.has(code);

// ---- the search of the sheet ----

/** Fewer letters are in every message. */
export const SEARCH_MIN = 2;

export interface ChatSearch {
  /** What is in the search field. */
  query: string;
  /** The answer for the words it names; null while it is on its way. */
  found: { query: string; hits: ChatSearchHit[] } | { query: string; error: string } | null;
}

export const NO_SEARCH: ChatSearch = { query: "", found: null };

export const searchWanted = (query: string): boolean => query.trim().length >= SEARCH_MIN;
