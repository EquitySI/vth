import { useState } from "react";
import type { BotsApi } from "../../api/bots";
import type { ScheduleInfo } from "../../api/types";
import { botAddress } from "../bots/bots";
import { useActive } from "../shared/active";
import { nowIso, unpaired, useRefreshOnReturn } from "../shared/refresh";
import { toErrorView, useResource } from "../shared/resource";
import { SchedulesView } from "./SchedulesView";

// The container of one bot's schedules: loads `bots schedules list` for the bot, and pauses or resumes one when its
// switch is pressed. No question: the switch shows its ring until the PC has answered.

export interface SchedulesProps {
  api: BotsApi | null;
  botId: string;
  navigate: (address: string) => void;
  onBack?: (() => void) | undefined;
}

export function Schedules({ api, botId, navigate, onBack }: SchedulesProps) {
  const [refusal, setRefusal] = useState<string | null>(null);
  const list = useResource((signal) => (api ? api.schedules(botId, signal) : unpaired()), { now: nowIso });
  useRefreshOnReturn(useActive(), list.refresh);
  const { patch } = list;

  const toggle = async (item: ScheduleInfo, on: boolean) => {
    if (!api) {
      return;
    }
    setRefusal(null);
    try {
      const next = await api.setEnabled(botId, item.id, on);
      patch((data) => ({ ...data, items: data.items.map((entry) => (entry.id === item.id ? { ...entry, ...next } : entry)) }));
    } catch (error) {
      setRefusal(toErrorView(error).message);
    }
  };

  return (
    <SchedulesView
      state={list.state}
      refusal={refusal}
      onBack={onBack}
      onRetry={list.retry}
      onOpen={(item) => navigate(`${botAddress(botId)}/schedule/${encodeURIComponent(item.id)}`)}
      onToggle={toggle}
      onDismiss={() => setRefusal(null)}
    />
  );
}
