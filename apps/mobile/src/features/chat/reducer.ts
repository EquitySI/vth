import type { CliEvent } from "../../api/transport";
import type { ChatMessage } from "../../api/types";
import { RemoteError } from "../../api/errors";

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
  const next = step(turn, event);
  return isFinal(next) ? { ...next, endedAt: now } : next;
}

/** Stop pressed: the turn ends as `cancelled` and keeps its text. */
export function stopTurn(turn: Turn, now: number = Date.now()): Turn {
  return isFinal(turn) ? turn : { ...turn, phase: "cancelled", endedAt: now };
}

function step(turn: Turn, event: CliEvent): Turn {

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
    const data = event.data as { message?: ChatMessage; session?: { id?: string } } | undefined;
    return {
      ...turn,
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

export function failTransport(turn: Turn, _error?: RemoteError, now: number = Date.now()): Turn {
  if (isFinal(turn)) {
    return turn;
  }
  return {
    ...turn,
    phase: "failed",
    error: "Connection lost. The reply may still finish on the PC; pull to refresh.",
    endedAt: now,
  };
}
