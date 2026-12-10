import React from "react";
import { Tabs } from "expo-router";
import { useTheme } from "../../src/theme/ThemeProvider";
import { useI18n } from "../../src/i18n";
import { AppShell } from "../../src/screens/app-shell/AppShell";
import { UpdateNoticeProvider } from "../../src/screens/app-shell/updateNotice";

// The app's shell (S-02, Spec 16 section 15): Menu, Home, Research, Live and Bots in a tab bar under 700 points and in a
// side rail from 700. The design's shell draws the bar, so the navigator draws none; every route of today stays here
// without a button of its own, so the links of Spec 30 section 14.9 and the pairing links keep working. It is declared
// with `tabBarButton: () => null`, not `href: null`: under expo-router 58 a screen with `href: null` cannot be opened by
// router.navigate, push or replace, so a row of a list, an alert or a link would do nothing.
export default function TabsLayout() {
  const { colors } = useTheme();
  const { t } = useI18n();
  const hidden = { tabBarButton: () => null };
  const legacy = (title: string) => ({ ...hidden, title, headerShown: true });

  return (
    <UpdateNoticeProvider>
      <AppShell>
        <Tabs
          tabBar={() => null}
          screenOptions={{
            headerShown: false,
            headerStyle: { backgroundColor: colors.surface },
            headerTintColor: colors.text,
          }}
        >
          <Tabs.Screen name="index" options={{ title: t.tabs.home }} />
          <Tabs.Screen name="research" options={{ title: "Research" }} />
          <Tabs.Screen name="live" options={{ title: "Live" }} />
          <Tabs.Screen name="bots/index" options={{ title: t.tabs.bots, headerShown: true }} />
          <Tabs.Screen name="menu" options={{ ...hidden, title: "Menu" }} />
          <Tabs.Screen name="settings" options={{ ...hidden, title: t.tabs.settings }} />
          <Tabs.Screen name="runs/index" options={legacy(t.tabs.runs)} />
          <Tabs.Screen name="runs/[id]" options={legacy(t.tabs.runDetail)} />
          <Tabs.Screen name="runs/compare" options={legacy(t.tabs.compareRuns)} />
          <Tabs.Screen name="paper" options={legacy(t.tabs.paper)} />
          <Tabs.Screen name="connectors" options={legacy(t.tabs.connectors)} />
          <Tabs.Screen name="bots/[id]/index" options={legacy(t.tabs.bot)} />
          <Tabs.Screen name="bots/[id]/memory" options={legacy(t.tabs.memory)} />
          <Tabs.Screen name="bots/[id]/schedules" options={legacy(t.tabs.schedules)} />
          <Tabs.Screen name="bots/[id]/schedule/[sid]" options={legacy(t.tabs.schedule)} />
          <Tabs.Screen name="bots/[id]/chat" options={legacy(t.tabs.botChat)} />
          <Tabs.Screen name="chat/index" options={legacy(t.tabs.chat)} />
          <Tabs.Screen name="chat/[session]" options={legacy(t.tabs.conversation)} />
        </Tabs>
      </AppShell>
    </UpdateNoticeProvider>
  );
}
