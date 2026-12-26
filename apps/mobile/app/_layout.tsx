import React, { useState } from "react";
import { View } from "react-native";
import { Stack, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ThemeProvider, useTheme } from "../src/theme/ThemeProvider";
import { I18nProvider, useI18n } from "../src/i18n";
import { ConnectionProvider, useConnection } from "../src/connection/provider";
import { SafeTop } from "../src/design/primitives/safetop";
import { ConnectionBanner } from "../src/screens/app-shell/ConnectionNotice";
import { ShellShape } from "../src/screens/app-shell/ShellShape";
import { AlertCountsProvider } from "../src/features/alerts/AlertCountsProvider";
import { useDevicePrefs } from "../src/prefs/store";
import { AppPrefsProvider } from "../src/screens/shared/appPrefs";

/** The routes with the app's shell around them, which draws the banner of the connection itself. */
const SHELLED: ReadonlySet<string> = new Set(["(tabs)", "alphas", "datasets", "alerts"]);

function RootNavigation() {
  const { state, pairing } = useConnection();
  const { colors } = useTheme();
  const { t } = useI18n();
  const segments = useSegments();

  // The shape of the shell, not a spinner, until the first check answers (Spec 16 section 17.6). A later check leaves
  // the navigator mounted: without it the open screen is lost, and a move to another route remounts the whole app.
  const [checked, setChecked] = useState(false);
  if (!checked && state !== "checking") {
    setChecked(true);
  }
  if (!checked && state === "checking") {
    return <ShellShape />;
  }

  // Without a pairing Pair is the only screen there is, so nothing of the PC stays on the screen or behind it.
  const paired = pairing !== null && state !== "unpaired" && state !== "unauthorized";

  return (
    <View style={{ flex: 1, backgroundColor: colors.background }}>
      {SHELLED.has(segments[0] ?? "") ? null : <ConnectionBanner />}
      <Stack
        screenOptions={{
          headerStyle: {
            backgroundColor: colors.surface,
          },
          headerTintColor: colors.text,
          contentStyle: {
            backgroundColor: colors.background,
          },
        }}
      >
        <Stack.Protected guard={paired}>
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen
            name="alphas/index"
            options={{
              headerShown: true,
              title: t.tabs.alphas,
            }}
          />
          <Stack.Screen
            name="alphas/[name]"
            options={{
              headerShown: true,
              title: t.tabs.alphaDetail,
            }}
          />
          <Stack.Screen
            name="alerts"
            options={{
              headerShown: true,
              title: t.alerts.title,
            }}
          />
          <Stack.Screen
            name="datasets/index"
            options={{
              headerShown: true,
              title: t.tabs.datasets,
            }}
          />
          <Stack.Screen
            name="datasets/[id]"
            options={{
              headerShown: true,
              title: t.tabs.datasetDetail,
            }}
          />
        </Stack.Protected>
        <Stack.Screen
          name="pair"
          options={{
            headerShown: false,
            presentation: "modal",
          }}
        />
      </Stack>
    </View>
  );
}

function BelowStatusBar() {
  const { isDark, colors } = useTheme();
  return (
    <SafeTop color={colors.background}>
      <StatusBar style={isDark ? "light" : "dark"} />
      <RootNavigation />
    </SafeTop>
  );
}

export default function RootLayout() {
  return (
    <I18nProvider>
      <ThemeProvider>
        <AppPrefsProvider value={useDevicePrefs()}>
          <ConnectionProvider>
            <AlertCountsProvider>
              <BelowStatusBar />
            </AlertCountsProvider>
          </ConnectionProvider>
        </AppPrefsProvider>
      </ThemeProvider>
    </I18nProvider>
  );
}
