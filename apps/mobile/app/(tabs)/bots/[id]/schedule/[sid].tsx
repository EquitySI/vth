import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useOpenAddress } from "../../../../../src/screens/app-shell/AppShell";
import { useBotsApi } from "../../../../../src/screens/bots/useBots";
import { InTabs, useBack } from "../../../../../src/screens/shared/routeChrome";
import { ScheduleDetail } from "../../../../../src/screens/schedules/ScheduleDetail";

export default function ScheduleRoute() {
  const { id, sid } = useLocalSearchParams<{ id: string; sid: string }>();
  const back = useBack(`/bots/${encodeURIComponent(String(id))}/schedules`);
  return (
    <InTabs>
      <ScheduleDetail api={useBotsApi()} botId={String(id)} id={String(sid)} navigate={useOpenAddress()} onBack={back} />
    </InTabs>
  );
}
