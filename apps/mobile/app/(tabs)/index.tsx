import React from "react";
import { useOpenAddress } from "../../src/screens/app-shell/AppShell";
import { Overview } from "../../src/screens/overview/Overview";

export default function HomeRoute() {
  return <Overview onOpen={useOpenAddress()} />;
}
