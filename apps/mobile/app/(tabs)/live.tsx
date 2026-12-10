import React from "react";
import { useShell } from "../../src/screens/app-shell/AppShell";
import { TabList, type TabScreen } from "../../src/screens/app-shell/TabList";

// Live opens the screens of today until NEXT-52 ports its views. Accounts appears when the PC holds one, as built.
const PAPER: TabScreen = { title: "Paper", address: "/paper", icon: "layers", note: "The paper session, its equity and its controls" };
const ACCOUNTS: TabScreen = { title: "Accounts", address: "/connectors", icon: "wallet", note: "The live accounts and their state, with Halt" };

export default function LiveRoute() {
  const { hasAccount } = useShell();
  return <TabList title="Live" label="Live screens" screens={hasAccount ? [PAPER, ACCOUNTS] : [PAPER]} />;
}
