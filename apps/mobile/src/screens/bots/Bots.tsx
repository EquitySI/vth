import { useMemo, useReducer } from "react";
import type { BotsApi } from "../../api/bots";
import type { ChatApi } from "../../design/contract/chat";
import { useResource } from "../shared/resource";
import { useNewChat } from "../chat/NewChatStarter";
import { nowIso, unpaired, useActive, useRefreshOnReturn } from "../runs/useResearch";
import { BotsView } from "./BotsView";
import { botAddress, botsReducer, initialBotsUi } from "./bots";
import { harnessText } from "./format";

// The container of S-21: loads the bots with their departments and keeps the search. The add button starts a chat
// (New chat, one tap: with a bot or the plain chat); creating a bot is the PC's.

export interface BotsProps {
  api: BotsApi | null;
  chat: ChatApi;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The open bot, marked in the list when this is a tablet's list pane. */
  active?: string | undefined;
}

export function Bots({ api, chat, navigate, active }: BotsProps) {
  const [ui, dispatch] = useReducer(botsReducer, initialBotsUi);
  const list = useResource((signal) => (api ? api.list(signal) : unpaired()), {
    now: nowIso,
    isEmpty: (view) => view.items.every((bot) => bot.kind === "father"),
  });
  useRefreshOnReturn(useActive(), list.refresh);
  const items = list.state.data?.items;
  const choices = useMemo(() => (items ?? []).map((bot) => ({ id: bot.id, name: bot.name, enabled: bot.enabled })), [items]);
  const engines = useMemo(() => Object.fromEntries((items ?? []).map((bot) => [bot.id, harnessText(bot.harness)])), [items]);
  const newChat = useNewChat(chat, navigate, choices, engines);
  return (
    <>
      <BotsView
        state={list.state}
        ui={ui}
        active={active}
        onRetry={list.retry}
        onQuery={(value) => dispatch({ type: "query", value })}
        onMore={() => dispatch({ type: "more" })}
        onOpen={(id) => navigate(botAddress(id))}
        onNewChat={newChat.open}
      />
      {newChat.sheet}
    </>
  );
}
