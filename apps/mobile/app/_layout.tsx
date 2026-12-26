import React, { useState } from "react";
import { View } from "react-native";
import { Stack, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ThemeProvider, useTheme } from "../src/theme/ThemeProvider";
import { useT } from "../src/design/i18n";
import { I18nProvider } from "../src/i18n";
import { ConnectionProvider, useConnection } from "../src/connection/provider";
import { SafeTop } from "../src/design/primitives/safetop";
import { ConnectionBanner } from "../src/screens/app-shell/ConnectionNotice";
import { ShellShape } from "../src/screens/app-shell/ShellShape";
import { AlertCountsProvider } from "../src/features/alerts/AlertCountsProvider";
import { PairingsUnreadable } from "../src/screens/app-shell/PairingsUnreadable";
import { ofOneComputer } from "../src/screens/app-shell/PerComputer";
import { useDevicePrefs } from "../src/prefs/store";
import { AppPrefsProvider } from "../src/screens/shared/appPrefs";

/** The routes with the app's shell around them, which draws the banner of the connection itself. */
const SHELLED: ReadonlySet<string> = new Set(["(tabs)", "alphas", "datasets", "alerts"]);

function RootNavigation() {
  const { state, computers, unreadable } = useConnection();
  const { colors } = useTheme();
  const t = useT();
  const segments = useSegments();

  // The shape of the shell, not a spinner, until the first check answers (Spec 16 section 17.6). A later check leaves
  // the navigator mounted: without it the open screen is lost, and a move to another route remounts the whole app.
  const [checked, setChecked] = useState(false);
  if (!checked && state !== "checking") {
    setChecked(true);
  }
  // What is paired could not be read: that is said, and nobody is asked to pair again.
  if (unreadable) {
    return <PairingsUnreadable />;
  }
  if (!checked && state === "checking") {
    return <ShellShape />;
  }

  // Without a computer that can be used Pair is the only screen there is, so nothing of a PC stays on the screen or behind it.
  const paired = computers.some((computer) => computer.link !== null || computer.unread);

  return (
    <View style={{ flex: 1, backgroundColor: colors.background }}>
      {SHELLED.has(segments[0] ?? "") ? null : <ConnectionBanner />}
      <Stack
        screenLayout={ofOneComputer}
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
              title: t("Alphas"),
            }}
          />
          <Stack.Screen
            name="alphas/[name]"
            options={{
              headerShown: true,
              title: t("Alpha"),
            }}
          />
          <Stack.Screen
            name="alerts"
            options={{
              headerShown: true,
              title: t("Alerts"),
            }}
          />
          <Stack.Screen
            name="datasets/index"
            options={{
              headerShown: true,
              title: t("Datasets"),
            }}
          />
          <Stack.Screen
            name="datasets/[id]"
            options={{
              headerShown: true,
              title: t("Dataset"),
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
