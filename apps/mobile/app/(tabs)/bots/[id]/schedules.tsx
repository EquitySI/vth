import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useOpenAddress } from "../../../../src/screens/app-shell/AppShell";
import { useBotsApi } from "../../../../src/screens/bots/useBots";
import { InTabs, useBack } from "../../../../src/screens/shared/routeChrome";
import { Schedules } from "../../../../src/screens/schedules/Schedules";

export default function BotSchedulesRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const back = useBack(`/bots/${encodeURIComponent(String(id))}`);
  return (
    <InTabs>
      <Schedules api={useBotsApi()} botId={String(id)} navigate={useOpenAddress()} onBack={back} />
    </InTabs>
  );
}
