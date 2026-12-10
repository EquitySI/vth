import React, { useEffect, useState } from "react";
import { Tabs } from "expo-router";
import { useTheme } from "../../src/theme/ThemeProvider";
import { useI18n } from "../../src/i18n";
import { useConnection } from "../../src/connection/provider";
import { listAccounts } from "../../src/features/connectors/api";
import { useAlertBadge } from "../../src/features/alerts/badge";

export default function TabsLayout() {
  const { colors } = useTheme();
  const { t } = useI18n();
  const { transport } = useConnection();
  const [hasConnectorAccounts, setHasConnectorAccounts] = useState(false);
  // The unread count of the alerts, on the Home tab so it shows on every tab (Spec 30 section 14.9).
  const alertBadge = useAlertBadge();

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
          title: t.tabs.home,
          tabBarLabel: t.tabs.home,
          tabBarBadge: alertBadge?.text,
          tabBarBadgeStyle: alertBadge
            ? {
                backgroundColor: alertBadge.background,
                color: alertBadge.foreground,
                opacity: alertBadge.dimmed ? 0.5 : 1,
              }
            : undefined,
        }}
      />
      <Tabs.Screen
        name="runs/index"
        options={{
          title: t.tabs.runs,
          tabBarLabel: t.tabs.runs,
        }}
      />
      <Tabs.Screen
        name="runs/[id]"
        options={{
          href: null,
          title: t.tabs.runDetail,
        }}
      />
      <Tabs.Screen
        name="runs/compare"
        options={{
          href: null,
          title: t.tabs.compareRuns,
        }}
      />
      <Tabs.Screen
        name="paper"
        options={{
          title: t.tabs.paper,
          tabBarLabel: t.tabs.paper,
        }}
      />
      <Tabs.Screen
        name="connectors"
        options={{
          href: hasConnectorAccounts ? undefined : null,
          title: t.tabs.connectors,
          tabBarLabel: t.tabs.connectors,
        }}
      />
      <Tabs.Screen
        name="bots/index"
        options={{
          title: t.tabs.bots,
          tabBarLabel: t.tabs.bots,
        }}
      />
      <Tabs.Screen
        name="bots/[id]/index"
        options={{
          href: null,
          title: t.tabs.bot,
        }}
      />
      <Tabs.Screen
        name="bots/[id]/memory"
        options={{
          href: null,
          title: t.tabs.memory,
        }}
      />
      <Tabs.Screen
        name="bots/[id]/schedules"
        options={{
          href: null,
          title: t.tabs.schedules,
        }}
      />
      <Tabs.Screen
        name="bots/[id]/schedule/[sid]"
        options={{
          href: null,
          title: t.tabs.schedule,
        }}
      />
      <Tabs.Screen
        name="bots/[id]/chat"
        options={{
          href: null,
          title: t.tabs.botChat,
        }}
      />
      <Tabs.Screen
        name="chat/index"
        options={{
          title: t.tabs.chat,
          tabBarLabel: t.tabs.chat,
        }}
      />
      <Tabs.Screen
        name="chat/[session]"
        options={{
          href: null,
          title: t.tabs.conversation,
        }}
      />
      <Tabs.Screen
        name="settings"
        options={{
          title: t.tabs.settings,
          tabBarLabel: t.tabs.settings,
        }}
      />
    </Tabs>
  );
}
