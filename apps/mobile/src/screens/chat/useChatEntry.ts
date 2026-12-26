import { useCallback, useEffect, useEffectEvent, useState } from "react";
import { chatListOf } from "../../api/chats";
import type { ChatSession as SessionInfo } from "../../api/types";
import type { ChatEntry } from "../../design/contract/chatList";
import { CHATS_MS } from "../chats/chats";
import { useActive } from "../shared/active";
import type { ChatClient } from "./client";

/** While the open chat works or waits, its row is read more often. */
export const WORK_MS = 5_000;

export interface ChatRow {
  /** What the list says of the open chat; null while it was not read, or does not have it. */
  entry: ChatEntry | null;
  /** The chats of the computer, newest first; null until the first read. */
  sessions: readonly SessionInfo[] | null;
  /** Read the list now. */
  refresh: () => void;
}

/** What the list of chats says of one chat, kept up to date while the chat is open and the app is in front (Spec 30 section
 * 6.8). A read that fails changes nothing: the next one is on its way. */
export function useChatEntry(client: Pick<ChatClient, "sessions">, id: string | undefined): ChatRow {
  const active = useActive() && id !== undefined;
  const [sessions, setSessions] = useState<readonly SessionInfo[] | null>(null);
  const [asked, setAsked] = useState(0);
  const pause = useEffectEvent((read: readonly SessionInfo[] | null) => {
    const state = (read ?? sessions)?.find((session) => session.id === id)?.work?.state;
    return state === "working" || state === "waiting" ? WORK_MS : CHATS_MS;
  });
  useEffect(() => {
    if (!active) {
      return undefined;
    }
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const next = (read: readonly SessionInfo[] | null) => {
      if (!controller.signal.aborted) {
        if (read) {
          setSessions(read);
        }
        timer = setTimeout(ask, pause(read));
      }
    };
    const ask = () => void client.sessions(controller.signal).then(next, () => next(null));
    ask();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [active, client, id, asked]);
  const found = sessions?.find((session) => session.id === id);
  return {
    entry: found ? (chatListOf([found], null, { id: "", name: "" }).items[0] ?? null) : null,
    sessions,
    refresh: useCallback(() => setAsked((count) => count + 1), []),
  };
}
