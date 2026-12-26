import React from "react";
import { useLocalSearchParams } from "expo-router";
import { useOpenAddress } from "../../../../src/screens/app-shell/AppShell";
import { BotDetail } from "../../../../src/screens/bot-detail/BotDetail";
import { useBotsApi } from "../../../../src/screens/bots/useBots";
import { InTabs, useBack } from "../../../../src/screens/shared/routeChrome";

export default function BotDetailRoute() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const back = useBack("/agents");
  return (
    <InTabs>
      <BotDetail api={useBotsApi()} id={String(id)} navigate={useOpenAddress()} onBack={back} />
    </InTabs>
  );
}
