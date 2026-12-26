import React from "react";
import { Tabs } from "expo-router";
import { useTheme } from "../../src/theme/ThemeProvider";
import { useT } from "../../src/design/i18n";
import { AppShell } from "../../src/screens/app-shell/AppShell";
import { ofOneComputer } from "../../src/screens/app-shell/PerComputer";

// The app's shell (Spec 16 section 15): eight places in the person's order, in a tab bar with More under 700 points and in a
// side rail from 700. The shell draws them, so the navigator draws no bar: every route is declared without a button of its
// own. It is declared with `tabBarButton: () => null`, not `href: null`: under expo-router 58 a screen with `href: null`
// cannot be opened by router.navigate, push or replace, so a row of a list, an alert or a link would do nothing.
// The routes after the places are pages of before: links and rows of the screens of today still open them.
export default function TabsLayout() {
  const { colors } = useTheme();
  // The navigator draws these headers, not the kit, so their titles are put into the language here.
  const t = useT();
  const hidden = { tabBarButton: () => null };
  const place = (title: string) => ({ ...hidden, title });
  const legacy = (title: string) => ({ ...hidden, title, headerShown: true });

  return (
    <AppShell>
      <Tabs
        tabBar={() => null}
        screenLayout={ofOneComputer}
        screenOptions={{
          headerShown: false,
          headerStyle: { backgroundColor: colors.surface },
          headerTintColor: colors.text,
        }}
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
        <Tabs.Screen name="research" options={place("Research")} />
        <Tabs.Screen name="bots/index" options={place("Agents")} />
        <Tabs.Screen name="runs/index" options={legacy(t("Runs"))} />
        <Tabs.Screen name="runs/[id]" options={legacy(t("Run"))} />
        <Tabs.Screen name="runs/compare" options={legacy(t("Compare runs"))} />
        <Tabs.Screen name="paper" options={legacy(t("Paper"))} />
        <Tabs.Screen name="connectors" options={legacy(t("Accounts"))} />
        <Tabs.Screen name="bots/[id]/index" options={legacy(t("Agent"))} />
        <Tabs.Screen name="bots/[id]/memory" options={legacy(t("Memory"))} />
        <Tabs.Screen name="bots/[id]/schedules" options={legacy(t("Schedules"))} />
        <Tabs.Screen name="bots/[id]/schedule/[sid]" options={legacy(t("Schedule"))} />
        <Tabs.Screen name="bots/[id]/chat" options={legacy(t("Chat"))} />
      </Tabs>
    </AppShell>
  );
}
