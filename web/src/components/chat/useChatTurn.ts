import { useCallback, useRef, useState } from "react";
import { errorText, stream } from "../../api/cli";
import type { DockContextEvent } from "../../api/dock-types";
import type { Envelope, StreamHandle } from "../../api/transport";

/**
 * The states of one turn: `sending` until the first text arrives, `streaming` while it grows, then
 * `done`, `not_sent` (with the reason, and Retry sends the same text again) or `stopped` (by Stop).
 */
export type TurnPhase = "sending" | "streaming" | "done" | "not_sent" | "stopped";

export interface ChatTurn {
  /** Grows with every send, so a late event of an older turn changes nothing. */
  seq: number;
  prompt: string;
  text: string;
  notice: string | null;
  phase: TurnPhase;
  startedAt: number;
  endedAt: number | null;
  reason: string | null;
  /** What the `start` event says about the page context that went with the prompt; null when none was sent. */
  context: DockContextEvent | null;
}

export interface ChatTurnHooks {
  /** The session id the command reports (`start` event or result), for a turn that made a new session. */
  onSession?: (id: string) => void;
  /** Runs when the command ended, before `done`, so the transcript can reload the stored messages first. */
  onSettled?: (sessionId: string | null) => Promise<void> | void;
}

export const isActive = (turn: ChatTurn | null) => turn?.phase === "sending" || turn?.phase === "streaming";

/** `--context-url <url>` goes before `--`, so the text after it is never read as an option. */
function withContext(argv: string[], contextUrl: string | null | undefined): string[] {
  if (!contextUrl) return argv;
  const at = argv.indexOf("--");
  const head = at < 0 ? argv : argv.slice(0, at);
  return [...head, "--context-url", contextUrl, ...(at < 0 ? [] : argv.slice(at))];
}

function contextOf(value: unknown): DockContextEvent | null {
  return value && typeof value === "object" && "url" in value && typeof value.url === "string" ? (value as DockContextEvent) : null;
}

function sessionOf(value: unknown): string | null {
  if (value && typeof value === "object" && "id" in value && typeof value.id === "string") return value.id;
  return null;
}

/** One turn of a chat: sends an argv as a stream and follows its events. */
export function useChatTurn(hooks: ChatTurnHooks = {}) {
  const [turn, setTurn] = useState<ChatTurn | null>(null);
  const seq = useRef(0);
  const handle = useRef<StreamHandle | null>(null);
  const stopped = useRef(false);
  const hooksRef = useRef(hooks);
  hooksRef.current = hooks;

  const update = useCallback((n: number, change: (t: ChatTurn) => ChatTurn) => {
    setTurn((t) => (t && t.seq === n ? change(t) : t));
  }, []);

  const send = useCallback(
    async (prompt: string, argv: string[], contextUrl?: string | null) => {
      seq.current += 1;
      const n = seq.current;
      stopped.current = false;
      let sessionId: string | null = null;
      const noteSession = (id: string | null) => {
        if (id && id !== sessionId) {
          sessionId = id;
          hooksRef.current.onSession?.(id);
        }
      };
      setTurn({ seq: n, prompt, text: "", notice: null, phase: "sending", startedAt: Date.now(), endedAt: null, reason: null, context: null });

      let envelope: Envelope | null = null;
      let failure: string | null = null;
      try {
        const h = await stream(withContext(argv, contextUrl), (ev) => {
          if (ev.event === "delta" && typeof ev.text === "string") {
            const piece = ev.text;
            update(n, (t) => (t.phase === "stopped" ? t : { ...t, phase: "streaming", text: t.text + piece }));
          } else if (ev.event === "notice" && typeof ev.message === "string") {
            const message = ev.message;
            update(n, (t) => ({ ...t, notice: message }));
          } else if (ev.event === "start") {
            noteSession(sessionOf(ev.session));
            const context = contextOf(ev.context);
            if (context) update(n, (t) => ({ ...t, context }));
          }
        });
        handle.current = h;
        if (stopped.current) h.cancel();
        envelope = await h.done;
      } catch (err) {
        failure = errorText(err);
      } finally {
        if (seq.current === n) handle.current = null;
      }

      if (envelope?.ok) noteSession(sessionOf((envelope.data as { session?: unknown } | undefined)?.session));
      else if (envelope) failure = envelope.error?.message ?? envelope.error?.code ?? "the command failed";

      await hooksRef.current.onSettled?.(sessionId);
      const endedAt = Date.now();
      update(n, (t) => {
        if (t.phase === "stopped") return t;
        if (failure !== null) return { ...t, phase: "not_sent", reason: failure, endedAt };
        return { ...t, phase: "done", endedAt };
      });
    },
    [update],
  );

  const stop = useCallback(() => {
    stopped.current = true;
    handle.current?.cancel();
    update(seq.current, (t) => (isActive(t) ? { ...t, phase: "stopped", endedAt: Date.now() } : t));
  }, [update]);

  const clear = useCallback(() => {
    if (isActive(turn)) stop();
    seq.current += 1;
    setTurn(null);
  }, [stop, turn]);

  return { turn, busy: isActive(turn), send, stop, clear };
}
