import { useState } from "react";
import type { BotsApi } from "../../api/bots";
import { chatAddress } from "../chat/context";
import { useActive } from "../shared/active";
import { nowIso, unpaired, useRefreshOnReturn } from "../shared/refresh";
import { toErrorView, useResource } from "../shared/resource";
import { ScheduleDetailView, initialScheduleUi, type ScheduleDetailUi } from "./ScheduleDetailView";

// The container of one schedule: loads it with its latest runs, pauses and resumes it from its switch, and runs it now
// once the person has said yes.

export interface ScheduleDetailProps {
  api: BotsApi | null;
  botId: string;
  id: string;
  navigate: (address: string) => void;
  onBack?: (() => void) | undefined;
}

export function ScheduleDetail({ api, botId, id, navigate, onBack }: ScheduleDetailProps) {
  const [ui, setUi] = useState<ScheduleDetailUi>(initialScheduleUi);
  const resource = useResource((signal) => (api ? api.schedule(botId, id, signal) : unpaired()), { now: nowIso });
  useRefreshOnReturn(useActive(), resource.refresh);
  const { patch, refresh } = resource;

  const toggle = async (on: boolean) => {
    if (!api) {
      return;
    }
    setUi((current) => ({ ...current, refusal: null }));
    try {
      const next = await api.setEnabled(botId, id, on);
      patch((view) => ({ ...view, detail: { ...view.detail, ...next } }));
    } catch (error) {
      setUi((current) => ({ ...current, refusal: toErrorView(error).message }));
    }
  };

  const run = () => {
    if (!api) {
      return;
    }
    setUi({ asking: false, running: true, refusal: null });
    api.runNow(botId, id).then(
      () => {
        setUi((current) => ({ ...current, running: false }));
        refresh();
      },
      (error: unknown) => setUi({ asking: false, running: false, refusal: toErrorView(error).message }),
    );
  };

  return (
    <ScheduleDetailView
      state={resource.state}
      ui={ui}
      onBack={onBack}
      onRetry={resource.retry}
      onToggle={toggle}
      onAskRun={() => setUi((current) => ({ ...current, asking: true }))}
      onRun={run}
      onCancel={() => setUi((current) => ({ ...current, asking: false }))}
      onDismiss={() => setUi((current) => ({ ...current, refusal: null }))}
      onOpenSession={(session) => navigate(chatAddress(session))}
    />
  );
}
