import { useEffect, useEffectEvent, useMemo, useState } from "react";
import { chatListOf, createChatsApi } from "../../api/chats";
import { useConnection } from "../../connection/provider";
import type { ScreenState } from "../../design/contract/common";
import { useAlertCounts } from "../../features/alerts/AlertCountsProvider";
import { useComputers, useNamedComputer } from "../app-shell/computers";
import { agentAddress } from "../app-shell/places";
import { newChatAddress } from "../chat/newChat";
import { CHATS_MS } from "../chats/chats";
import { useActive } from "../shared/active";
import { useAppPrefs } from "../shared/appPrefs";
import { nowIso, unpaired, useRefreshOnLink, useRefreshOnReturn } from "../shared/refresh";
import { useResource } from "../shared/resource";
import { useHalt } from "../trading-shared/useHalt";
import { useLiveApi } from "../trading-shared/useLiveApi";
import { FeedView, type FeedHandlers } from "./FeedView";
import { CARD_ROWS, FEED_MS, type FeedData, type StartUi } from "./feed";

// The container of the Feed: the chats, the agents, the unread alerts and the accounts of the computer the app is on, each read
// on its own when the Feed opens, on return, and again while it is in front (Spec 30 section 6.8). Halt is the one of Live.

const withData = <T, U>(state: ScreenState<T>, change: (data: T) => U): ScreenState<U> => ({ ...state, data: state.data === null ? null : change(state.data) });

export function Feed({ onOpen }: { onOpen: (address: string) => void }) {
  const { prefs } = useAppPrefs();
  const { transport, state: link } = useConnection();
  const { state: computers, current } = useComputers();
  const api = useMemo(() => (transport ? createChatsApi(transport) : null), [transport]);
  const accounts = useLiveApi();
  const active = useActive();
  const every = (refreshMs: number) => ({ now: nowIso, ...(active ? { refreshMs } : {}) });

  const sessions = useResource((signal) => (api ? api.sessions(signal) : unpaired()), every(CHATS_MS));
  const agents = useResource((signal) => (api ? api.agents(signal) : unpaired()), every(FEED_MS));
  const live = useResource((signal) => (accounts ? accounts.states(signal) : unpaired()), every(FEED_MS));
  const alerts = useResource((signal) => (api ? api.unread(CARD_ROWS, signal) : unpaired()), { now: nowIso });
  const halt = useHalt(accounts, {
    computer: useNamedComputer(),
    // The row says it at once; the next read has the last word, so an account that is resumed gets its Halt back.
    onHalted: (key) => live.patch((rows) => rows.map((account) => (account.key === key ? { ...account, status: "halted" } : account))),
  });
  const [start, setStart] = useState<StartUi | null>(null);

  const parts = { chats: sessions, agents, alerts, live };
  const refresh = () => Object.values(parts).forEach((part) => part.refresh());
  useRefreshOnReturn(active, refresh);
  useRefreshOnLink(link === "connected", refresh);

  // The app polls the counts of the alerts for every screen: other counts than the list's mean there is something to read.
  const { counts } = useAlertCounts();
  const onCounts = useEffectEvent((unread: number, newest: string | null) => {
    const shown = alerts.state.data;
    if (shown && (shown.unread !== unread || shown.newest !== newest)) {
      alerts.refresh();
    }
  });
  const unread = counts?.unread;
  const newest = counts?.newest ?? null;
  useEffect(() => {
    if (unread !== undefined) {
      onCounts(unread, newest);
    }
  }, [unread, newest]);

  const computer = computers.data?.find((row) => row.id === current);
  const data: FeedData = {
    chats: withData(sessions.state, (items) => chatListOf(items, agents.state.data, { id: computer?.id ?? "", name: computer?.name ?? "" })),
    agents: agents.state,
    alerts: alerts.state,
    live: live.state,
    computers,
  };
  /** Closes the start sheet with the Feed under it: Back returns to the cards. */
  const leave = (address: string) => {
    setStart(null);
    onOpen(address);
  };
  const handlers: FeedHandlers = {
    onGo: leave,
    onChat: (chat) => leave(`/chat?session=${encodeURIComponent(chat.id)}`),
    onAgent: (id) => leave(agentAddress(id, prefs.agentView)),
    onComputer: (one) => leave(one.state === "revoked" ? "/pair" : "/computers"),
    onRetry: (part) => {
      if (part !== "computers") {
        (part === "all" ? Object.values(parts) : [parts[part]]).forEach((one) => one.retry());
      }
    },
    onStart: setStart,
    onNewChat: (draft) => leave(newChatAddress(draft)),
    onPair: () => leave("/pair"),
  };
  return <FeedView data={data} current={current} halt={halt} start={start} handlers={handlers} />;
}
