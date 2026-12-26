import type { SendResult, TurnUsage } from "../../design/contract/chat";
import { ApiError } from "../../design/contract/common";
import { argv } from "../../api/argv";
import { RemoteError } from "../../api/errors";
import type { CliEvent, Envelope, StreamHandle, Transport } from "../../api/transport";
import type { ChatMessage } from "../../api/types";
import { messageRowOf } from "./client";
import type { TurnEnd } from "./composerModel";
import type { EngineChoice } from "./modelSheet";
import { reattach, isRetryable } from "./reattach";
import { failTransport, initialTurn, isFinal, reconnectTurn, reduce, stopTurn, type Turn } from "./reducer";

// The streamed `chat send`: one request, its re-attach after a dropped connection (Spec 30 section 11.5) and the Stop that
// cancels the attached call and the stream on the PC. The chat answers with its own harness and model; a message names
// others only when the person picked them here.

/** A turn that did not end with an answer: why, and what is known of the text (`end`). */
export class TurnFailed extends ApiError {
  constructor(
    message: string,
    public end: TurnEnd,
    public turn: Turn,
  ) {
    super({ code: end === "stopped" ? "ABORTED" : "COMMAND_ERROR", message, problems: [], retryable: false, command: "chat send" });
    this.name = "TurnFailed";
  }
}

/** A turn that ended, and what the follow-ups need to know of it: whether the PC had taken the text. */
export interface SentTurn {
  turn: Turn;
  end: TurnEnd;
}

/** The PC answered and refused: nothing of the call ran. */
const refusedBy = (error: unknown): boolean => error instanceof RemoteError && error.status >= 400 && error.status < 500 && error.status !== 408;

/** What the message says of the harness; nothing when the chat answers with its own. */
const flagsOf = (engine: EngineChoice): Parameters<typeof argv.chatSendExisting>[2] => ({
  harness: engine.harness,
  ...(engine.model === null ? {} : { model: engine.model }),
  ...(engine.level === null ? {} : { reasoning: engine.level }),
});

/** Sends `text` once and follows its turn to the end; `onTurn` gets every step of it. A dropped connection is attached
 * again and never sends the text again; `signal` is Stop. */
export async function sendTurn(
  transport: Transport,
  sessionId: string,
  text: string,
  onTurn: (turn: Turn) => void = () => undefined,
  signal?: AbortSignal,
  engine?: EngineChoice | null,
): Promise<SentTurn> {
  let turn: Turn = initialTurn(sessionId);
  let callId: string | null = null;
  let lastSeq = 0;
  let stopped = signal?.aborted === true;
  // The PC stores the text before it says `start` with the session; an error before that stored nothing.
  let taken = false;
  let refused = false;
  let attachCancel: (() => Promise<void>) | null = null;
  let handle: StreamHandle | null = null;

  const apply = (next: Turn) => {
    if (next !== turn) {
      turn = next;
      onTurn(turn);
    }
  };
  const onEvent = (event: CliEvent) => {
    if (event.event === "start" && typeof event.call_id === "string") {
      callId = event.call_id;
    }
    if (typeof event.seq === "number" && event.seq > lastSeq) {
      lastSeq = event.seq;
    }
    apply(reduce(turn, event));
    taken ||= turn.phase === "streaming" || turn.phase === "done";
  };
  if (stopped) {
    return { turn: stopTurn(turn), end: "refused" };
  }
  if (engine && [engine.harness, engine.model, engine.level].some((value) => value?.startsWith("-"))) {
    // It would be read as another flag.
    return { turn: { ...turn, phase: "failed", error: "The computer sent a name this app cannot use." }, end: "refused" };
  }

  // Stop: cancel the attached call, then the stream, on the PC.
  const stop = () => {
    stopped = true;
    void (async () => {
      if (attachCancel) {
        await attachCancel().catch(() => undefined);
      }
      if (handle) {
        await handle.cancel().catch(() => undefined);
      }
    })();
    apply(stopTurn(turn));
  };
  signal?.addEventListener("abort", stop, { once: true });

  try {
    try {
      handle = transport.stream(argv.chatSendExisting(sessionId, text, engine ? flagsOf(engine) : undefined), onEvent);
      const envelope: Envelope = await handle.done;
      if (!isFinal(turn) && envelope.ok) {
        const message = (envelope.data as { message?: ChatMessage } | null)?.message;
        onEvent({ event: "result", ok: true, data: { message } } as CliEvent);
      } else if (!envelope.ok) {
        refused = true;
        if (!isFinal(turn) && envelope.error) {
          // The reason came with the answer alone, not as an event before it.
          onEvent({ event: "error", error: envelope.error } as unknown as CliEvent);
        }
      }
    } catch (error) {
      // A detached call (its events carry `seq`) keeps running on the PC: re-attach to it.
      if (callId !== null && lastSeq > 0 && isRetryable(error) && !stopped) {
        apply(reconnectTurn(turn));
        try {
          await reattach(transport, callId, onEvent, {
            lastSeq: () => lastSeq,
            active: () => !stopped,
            onAttempt: (cancel) => {
              attachCancel = cancel;
            },
          });
        } catch (attachError) {
          if (attachError instanceof RemoteError && attachError.kind !== "ABORTED") {
            apply(failTransport(turn, attachError));
          }
          return { turn, end: stopped ? endOfStop(taken) : taken ? "lost" : "unsure" };
        }
      } else if (error instanceof RemoteError) {
        refused = refusedBy(error);
        if (error.kind !== "ABORTED") {
          apply(failTransport(turn, error));
        }
        return { turn, end: refused ? "refused" : stopped ? endOfStop(taken) : taken ? "lost" : "unsure" };
      } else {
        throw error;
      }
    }
  } finally {
    signal?.removeEventListener("abort", stop);
  }

  if (turn.phase === "done") {
    return { turn, end: "done" };
  }
  if (stopped || turn.phase === "cancelled") {
    return { turn, end: endOfStop(taken) };
  }
  return { turn, end: taken ? "failed" : refused || turn.phase === "failed" ? "refused" : "unsure" };
}

/** A text that was stopped before the PC said that it has it may be there all the same. */
const endOfStop = (taken: boolean): TurnEnd => (taken ? "stopped" : "unsure");

/** The send of a reply that somebody waits for: `onDelta` gets the text so far and the whole turn at every step. */
export function streamSend(transport: Transport) {
  return async (sessionId: string, text: string, onDelta: (soFar: string, turn: Turn) => void, signal?: AbortSignal): Promise<SendResult> => {
    const { turn, end } = await sendTurn(transport, sessionId, text, (next) => onDelta(next.text, next), signal);
    if (end !== "done" || turn.message === null) {
      throw new TurnFailed(turn.error ?? (end === "stopped" ? "Stopped" : "The reply did not come."), end === "done" ? "failed" : end, turn);
    }
    return { message: messageRowOf(turn.message), usage: (turn.message.usage as TurnUsage | null) ?? null };
  };
}
