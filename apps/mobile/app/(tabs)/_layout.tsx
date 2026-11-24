import React, { useEffect, useState } from "react";
import { Tabs } from "expo-router";
import { useTheme } from "../../src/theme/ThemeProvider";
import { useConnection } from "../../src/connection/provider";
import { listAccounts } from "../../src/features/connectors/api";

export default function TabsLayout() {
  const { colors } = useTheme();
  const { transport } = useConnection();
  const [hasConnectorAccounts, setHasConnectorAccounts] = useState(false);

  // The tab exists only when the paired server reports connector accounts (Spec 33 D11).
  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (cancelled) return;
      if (!transport) {
        setHasConnectorAccounts(false);
        return;
      }
      listAccounts(transport)
        .then((accounts) => {
          if (!cancelled) setHasConnectorAccounts(accounts.length > 0);
        })
        .catch(() => {
          // An error is not "no accounts": show the tab so the screen can name the code.
          if (!cancelled) setHasConnectorAccounts(true);
        });
    });
    return () => {
      cancelled = true;
    };
  }, [transport]);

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
        name="connectors"
        options={{
          href: hasConnectorAccounts ? undefined : null,
          title: "Connectors",
          tabBarLabel: "Connectors",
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
