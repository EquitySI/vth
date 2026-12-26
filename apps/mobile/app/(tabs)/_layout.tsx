import React from "react";
import { Tabs } from "expo-router";
import { AppShell } from "../../src/screens/app-shell/AppShell";
import { ofOneComputer } from "../../src/screens/app-shell/PerComputer";

// The app's shell (Spec 16 section 15): eight places in the person's order, in a tab bar with More under 700 points and in a
// side rail from 700. The shell draws them, so the navigator draws no bar: every route is declared without a button of its
// own. It is declared with `tabBarButton: () => null`, not `href: null`: under expo-router 58 a screen with `href: null`
// cannot be opened by router.navigate, push or replace, so a row of a list, an alert or a link would do nothing.
const place = (title: string) => ({ tabBarButton: () => null, title });

export default function TabsLayout() {
  return (
    <AppShell>
      <Tabs
        tabBar={() => null}
        screenLayout={ofOneComputer}
        screenOptions={{ headerShown: false }}
      >
        <Tabs.Screen name="index" options={place("Feed")} />
        <Tabs.Screen name="feed" options={place("Feed")} />
        <Tabs.Screen name="agents/index" options={place("Agents")} />
        <Tabs.Screen name="agents/[id]" options={place("Agent")} />
        <Tabs.Screen name="agents/schedules" options={place("Schedules")} />
        <Tabs.Screen name="chat/index" options={place("Chats")} />
        <Tabs.Screen name="chat/[session]" options={place("Chat")} />
        <Tabs.Screen name="live" options={place("Live")} />
        <Tabs.Screen name="activity" options={place("Activity")} />
        <Tabs.Screen name="usage" options={place("Usage")} />
        <Tabs.Screen name="settings/index" options={place("Settings")} />
        <Tabs.Screen name="settings/[page]" options={place("Settings")} />
        <Tabs.Screen name="computers/index" options={place("Computers")} />
        <Tabs.Screen name="computers/[id]" options={place("Computer")} />
      </Tabs>
    </AppShell>
  );
}
