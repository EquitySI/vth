import { useReducer } from "react";
import type { BotsApi } from "../../api/bots";
import { useResource } from "../shared/resource";
import { newChatAddress } from "../chat/newChat";
import { useActive } from "../shared/active";
import { nowIso, unpaired, useRefreshOnReturn } from "../shared/refresh";
import { BotsView } from "./BotsView";
import { botAddress, botsReducer, initialBotsUi } from "./bots";

// The container of S-21: loads the bots with their departments and keeps the search. The add button opens New chat.

export interface BotsProps {
  api: BotsApi | null;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  /** The open bot, marked in the list when this is a tablet's list pane. */
  active?: string | undefined;
}

export function Bots({ api, navigate, active }: BotsProps) {
  const [ui, dispatch] = useReducer(botsReducer, initialBotsUi);
  const list = useResource((signal) => (api ? api.list(signal) : unpaired()), {
    now: nowIso,
    isEmpty: (view) => view.items.every((bot) => bot.kind === "father"),
  });
  useRefreshOnReturn(useActive(), list.refresh);
  return (
    <BotsView
      state={list.state}
      ui={ui}
      active={active}
      onRetry={list.retry}
      onQuery={(value) => dispatch({ type: "query", value })}
      onMore={() => dispatch({ type: "more" })}
      onOpen={(id) => navigate(botAddress(id))}
      onNewChat={() => navigate(newChatAddress())}
    />
  );
}
