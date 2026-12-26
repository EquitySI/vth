import { useReducer, useState } from "react";
import type { BotsApi } from "../../api/bots";
import { botAddress } from "../bots/bots";
import { chatAddress } from "../chat/context";
import { useActive } from "../shared/active";
import { nowIso, unpaired, useRefreshOnReturn } from "../shared/refresh";
import { toErrorView, useResource } from "../shared/resource";
import { BotDetailView } from "./BotDetailView";
import { botDetailReducer, initialBotDetailUi } from "./botDetail";

// The container of S-22: loads one bot with its chats, schedules and latest runs, and opens its chat. Read only.

export interface BotDetailProps {
  api: BotsApi | null;
  id: string;
  /** Go to an address of this app. */
  navigate: (address: string) => void;
  onBack?: (() => void) | undefined;
}

export function BotDetail({ api, id, navigate, onBack }: BotDetailProps) {
  const [ui, dispatch] = useReducer(botDetailReducer, initialBotDetailUi);
  const [chatting, setChatting] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const resource = useResource((signal) => (api ? api.show(id, signal) : unpaired()), { now: nowIso });
  useRefreshOnReturn(useActive(), resource.refresh);

  // Chat: the bot's latest chat, or a new one with it (`chat sessions new --bot`), then open it.
  const chat = () => {
    if (!api || chatting) {
      return;
    }
    setChatting(true);
    setRefusal(null);
    api.chatOf(id).then(
      (session) => {
        setChatting(false);
        navigate(chatAddress(session));
      },
      (error: unknown) => {
        setChatting(false);
        setRefusal(toErrorView(error).message);
      },
    );
  };

  return (
    <BotDetailView
      state={resource.state}
      ui={ui}
      onBack={onBack}
      onRetry={resource.retry}
      onChat={chat}
      chatting={chatting}
      refusal={refusal}
      onOpenSession={(session) => navigate(chatAddress(session))}
      onOpenSchedule={(schedule) => navigate(`${botAddress(id)}/schedule/${encodeURIComponent(schedule)}`)}
      onAllSchedules={() => navigate(`${botAddress(id)}/schedules`)}
      onMore={(listing) => dispatch({ type: "more", listing })}
    />
  );
}
