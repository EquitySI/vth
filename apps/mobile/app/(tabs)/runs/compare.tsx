import React from "react";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useOpenAddress } from "../../../src/screens/app-shell/AppShell";
import { Compare } from "../../../src/screens/compare/Compare";
import { InTabs } from "../../../src/screens/shared/routeChrome";
import { useResearchApi } from "../../../src/screens/runs/useResearch";

// `?ids=a,b,c` is the address of today's design; `?id1=&id2=` is the address the app has always opened.
export default function CompareRoute() {
  const { ids, id1, id2 } = useLocalSearchParams<{ ids?: string; id1?: string; id2?: string }>();
  const open = useOpenAddress();
  const router = useRouter();
  const named = (ids ?? [id1, id2].filter(Boolean).join(",")).split(",").filter((id) => id !== "");
  const onNavigate = (address: string) => {
    const moved = new URLSearchParams(address.split("?")[1] ?? "").get("ids");
    if (address.startsWith("/runs/compare") && moved !== null) {
      router.setParams({ ids: moved, id1: undefined, id2: undefined });
    } else {
      open(address);
    }
  };
  return (
    <InTabs>
      <Compare api={useResearchApi()} ids={named} onNavigate={onNavigate} />
    </InTabs>
  );
}
