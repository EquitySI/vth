import type { ChatApi, SendResult, TurnUsage } from "../../design/contract/chat";
import { ApiError } from "../../design/contract/common";
import { argv } from "../../api/argv";
import { messageRowOf } from "../../api/bots";
import { RemoteError } from "../../api/errors";
import type { CliEvent, Envelope, StreamHandle, Transport } from "../../api/transport";
import type { ChatMessage } from "../../api/types";
import { reattach, isRetryable } from "./reattach";
import { failTransport, initialTurn, isFinal, reconnectTurn, reduce, stopTurn, type Turn } from "./reducer";

// The streamed `chat send` of the Chat screen. It is the stream of the old Chat screen, moved: the same argv, the same
// reducer, the same re-attach after a dropped connection (Spec 30 section 11.5) and the same Stop that cancels the
// attached call and the stream on the PC. The phone sends no harness, model or reasoning flag: the chat answers with
// its own.

const failure = (message: string, code = "COMMAND_ERROR"): ApiError =>
  new ApiError({ code, message, problems: [], retryable: false, command: "chat send" });

export function streamSend(transport: Transport): ChatApi["send"] {
  return async (sessionId, text, onDelta, signal): Promise<SendResult> => {
    let turn: Turn = initialTurn(sessionId);
    let callId: string | null = null;
    let lastSeq = 0;
    let stopped = false;
    let attachCancel: (() => Promise<void>) | null = null;
    let handle: StreamHandle | null = null;

    const apply = (next: Turn) => {
      turn = next;
    };
    const onEvent = (event: CliEvent) => {
      if (event.event === "start" && typeof event.call_id === "string") {
        callId = event.call_id;
      }
      if (typeof event.seq === "number" && event.seq > lastSeq) {
        lastSeq = event.seq;
      }
      const before = turn.text;
      apply(reduce(turn, event));
      if (turn.text !== before) {
        onDelta(turn.text);
      }
    };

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
    if (signal?.aborted) {
      throw new DOMException("Stopped", "AbortError");
    }
    signal?.addEventListener("abort", stop, { once: true });

    try {
      try {
        handle = transport.stream(argv.chatSendExisting(sessionId, text), onEvent);
        const envelope: Envelope = await handle.done;
        if (!isFinal(turn) && envelope.ok) {
          const message = (envelope.data as { message?: ChatMessage } | null)?.message;
          apply(reduce(turn, { event: "result", ok: true, data: { message } } as CliEvent));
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
          }
        } else if (error instanceof RemoteError && error.kind !== "ABORTED") {
          apply(failTransport(turn, error));
        } else if (!(error instanceof RemoteError)) {
          throw error;
        }
      }
    } finally {
      signal?.removeEventListener("abort", stop);
    }

    if (stopped || turn.phase === "cancelled") {
      throw new DOMException("Stopped", "AbortError");
    }
    if (turn.phase === "failed" || turn.message === null) {
      throw failure(turn.error ?? "The reply did not come.");
    }
    return { message: messageRowOf(turn.message), usage: (turn.message.usage as TurnUsage | null) ?? null };
  };
}
