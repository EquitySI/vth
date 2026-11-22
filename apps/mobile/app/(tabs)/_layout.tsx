import React from "react";
import { Tabs } from "expo-router";
import { useTheme } from "../../src/theme/ThemeProvider";

export default function TabsLayout() {
  const { colors } = useTheme();

  return (
    <Tabs
      screenOptions={{
        tabBarStyle: {
          backgroundColor: colors.surface,
          borderTopColor: colors.border,
        },
        tabBarActiveTintColor: colors.primary,
        tabBarInactiveTintColor: colors.textSecondary,
        headerStyle: {
          backgroundColor: colors.surface,
        },
        headerTintColor: colors.text,
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: "Home",
          tabBarLabel: "Home",
        }}
      />
      <Tabs.Screen
        name="runs/index"
        options={{
          title: "Runs",
          tabBarLabel: "Runs",
        }}
      />
      <Tabs.Screen
        name="runs/[id]"
        options={{
          href: null,
          title: "Run Detail",
        }}
      />
      <Tabs.Screen
        name="runs/compare"
        options={{
          href: null,
          title: "Compare Runs",
        }}
      />
      <Tabs.Screen
        name="paper"
        options={{
          title: "Paper",
          tabBarLabel: "Paper",
        }}
      />
      <Tabs.Screen
        name="bots/index"
        options={{
          title: "Bots",
          tabBarLabel: "Bots",
        }}
      />
      <Tabs.Screen
        name="bots/[id]/index"
        options={{
          href: null,
          title: "Bot",
        }}
      />
      <Tabs.Screen
        name="bots/[id]/memory"
        options={{
          href: null,
          title: "Memory",
        }}
      />
      <Tabs.Screen
        name="bots/[id]/schedules"
        options={{
          href: null,
          title: "Schedules",
        }}
      />
      <Tabs.Screen
        name="bots/[id]/schedule/[sid]"
        options={{
          href: null,
          title: "Schedule",
        }}
      />
      <Tabs.Screen
        name="bots/[id]/chat"
        options={{
          href: null,
          title: "Bot Chat",
        }}
      />
      <Tabs.Screen
        name="chat/index"
        options={{
          title: "Chat",
          tabBarLabel: "Chat",
        }}
      />
      <Tabs.Screen
        name="chat/[session]"
        options={{
          href: null,
          title: "Conversation",
        }}
      />
      <Tabs.Screen
        name="settings"
        options={{
          title: "Settings",
          tabBarLabel: "Settings",
        }}
      />
    </Tabs>
  );
}
