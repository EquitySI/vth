import React from "react";
import { TabList, type TabScreen } from "../../src/screens/app-shell/TabList";

// Research opens the screens of today until NEXT-54 ports its views.
const SCREENS: readonly TabScreen[] = [
  { title: "Alphas", address: "/alphas", icon: "flask", note: "The library of alphas on the PC" },
  { title: "Runs", address: "/runs", icon: "runs", note: "Backtests and optimizations, and Compare" },
  { title: "Data", address: "/datasets", icon: "database", note: "The datasets of the PC" },
];

export default function ResearchRoute() {
  return <TabList title="Research" label="Research screens" screens={SCREENS} />;
}
