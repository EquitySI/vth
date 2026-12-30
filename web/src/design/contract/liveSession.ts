import type { IsoTime } from "./common";

// The live session of one account (Spec 33 sections 14.8 and 14.9, `vt.live.session.v1`), as the account page and the chat
// read it with `live status ACCOUNT`. Field names and types are the schema's. The web only shows a session: it starts and
// stops none.

/** The states and reasons known today. The PC may send another one: a client then shows the word it got. */
export type SessionState = "none" | "starting" | "running" | "waiting" | "stopping" | "stopped";
export type WaitReason = "VENUE" | "SIGN_IN" | "SETTLING" | "FEED" | "RESTART";
export type BarState = "deciding" | "done" | "skipped" | "failed" | "unsettled";

export interface SessionBar {
  at: IsoTime;
  state: BarState | (string & {});
  /** Why, as the session says it; the code of an error for a failed bar. */
  reason: string | null;
  /** Why a failed bar failed, when the PC can say it. */
  message?: string | null | undefined;
}

export interface SessionWait {
  reason: WaitReason | (string & {});
  since: IsoTime;
  next_try: IsoTime | null;
  message: string;
}

export interface SessionStop {
  code: string;
  message: string;
  /** The code of the error behind the stop. */
  cause: string | null;
}

export interface LiveSession {
  /** "<connector>:<account>". */
  account: string;
  state: SessionState | (string & {});
  /** The process is gone and nothing that runs now starts it again. */
  needs_restart: boolean;
  session: string | null;
  started_at: IsoTime | null;
  /** `user` or `bot:<id>`. */
  started_by: string | null;
  stopped_at: IsoTime | null;
  stop: SessionStop | null;
  max_order_value: number | null;
  max_orders_per_bar: number | null;
  bar: SessionBar | null;
  counts: { decided: number; skipped: number; failed: number; orders: number; errors: number } | null;
  wait: SessionWait | null;
  /** How often it came back after its process was gone. */
  back: { count: number; last_at: IsoTime | null } | null;
}

/** The code of a stop that somebody asked for. */
export const ASKED_STOP = "LIVE_SESSION_STOPPED";

/** The connectors a session can run on: the rows of `DEMO_ENDPOINTS` (`vector_trading/connectors/demo_guard.py`). */
const DEMO_CONNECTORS: readonly string[] = ["binance-demo", "binance-sandbox", "dnse-sandbox", "dnse-lightspeed-api-v2-sandbox"];

/** Whether the account of this key is one of a demo connector: no other account has a session. */
export const isDemoAccount = (key: string): boolean => DEMO_CONNECTORS.includes(key.split(":")[0] ?? "");

const WAIT_WORDS: Readonly<Record<string, string>> = {
  VENUE: "The venue does not answer",
  SIGN_IN: "The venue needs a sign-in",
  SETTLING: "An order is not settled yet",
  FEED: "The price stream is not there",
  RESTART: "The session starts again",
};

/** Why it waits, in words; null for a reason this version does not know: the message then stands alone. */
export const waitWords = (reason: string): string | null => WAIT_WORDS[reason] ?? null;
