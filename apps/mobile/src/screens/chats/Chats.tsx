import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import { chatListOf, createChatsApi } from "../../api/chats";
import { useConnection } from "../../connection/provider";
import type { ChatEntry, ChatList } from "../../design/contract/chatList";
import { useComputers } from "../app-shell/computers";
import { titleText } from "../chat/format";
import { useActive } from "../shared/active";
import { nowIso, unpaired, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { ChatsView } from "./ChatsView";
import { CHATS_MS, chatsReducer, initialChatsUi, newlyWaiting, type ChatShow, type ChatsUi } from "./chats";

// The container of the Chats list: the chats of the paired computer, read when the list opens, on return, and every 15 s while
// it is in front. The search and the filters outlive the screen, so Back from a chat returns to the same list.

export interface ChatsProps {
  /** The chat that is open beside the list. */
  current?: string | undefined;
  /** What the address asks to show (`/chat?show=waiting`, from the Feed). */
  show?: ChatShow | undefined;
  /** Counts what was done to a chat beside the list: the list reads again when it changes. */
  changes?: number | undefined;
  onOpen: (chat: ChatEntry) => void;
  onNew: () => void;
}

/** The list as it was left, with the computer it is about. */
let left: { computer: string; ui: ChatsUi } | null = null;

export function Chats({ current, show, changes = 0, onOpen, onNew }: ChatsProps) {
  const { transport, state: link } = useConnection();
  const { state: computers, current: here } = useComputers();
  const api = useMemo(() => (transport ? createChatsApi(transport) : null), [transport]);
  const computer = computers.data?.find((row) => row.id === here);
  const active = useActive();
  const before = useRef<ChatList | null>(null);
  const [news, setNews] = useState<string>();

  const load = async (signal: AbortSignal): Promise<ChatList> => {
    if (!api || !computer) {
      return unpaired();
    }
    // The names of the agents: a failure here costs the names, not the list.
    const [sessions, agents] = await Promise.all([api.sessions(signal), api.agents(signal).catch(() => null)]);
    const list = chatListOf(sessions, agents, { id: computer.id, name: computer.name });
    const [first] = newlyWaiting(before.current, list);
    before.current = list;
    if (first) {
      setNews(`${titleText(first.title)} waits for you.`);
    }
    return list;
  };
  const { state, retry, refresh } = useResource(load, {
    now: nowIso,
    isEmpty: (list) => list.items.length === 0 && list.silent.length === 0,
    ...(active ? { refreshMs: CHATS_MS } : {}),
  });
  useRefreshOnReturn(active, refresh);
  useRefreshOnLink(link === "connected", refresh);
  const seen = useRef(changes);
  useEffect(() => {
    if (seen.current !== changes) {
      seen.current = changes;
      refresh();
    }
  }, [changes, refresh]);

  const [ui, dispatch] = useReducer(chatsReducer, undefined, () => ({
    ...initialChatsUi,
    ...(show ? { show } : left?.computer === here ? { ...left.ui, sheet: false } : {}),
  }));
  useEffect(() => {
    left = here ? { computer: here, ui } : null;
  }, [here, ui]);
  return (
    <ChatsView
      state={state}
      ui={ui}
      computers={computers.data ?? undefined}
      current={current}
      news={news}
      onUi={dispatch}
      onRetry={retry}
      onOpen={onOpen}
      onNew={onNew}
    />
  );
}
