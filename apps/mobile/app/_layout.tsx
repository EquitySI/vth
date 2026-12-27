import React, { useState } from "react";
import { View } from "react-native";
import { Stack, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ThemeProvider, useTheme } from "../src/theme/ThemeProvider";
import { I18nProvider } from "../src/i18n";
import { ConnectionProvider, useConnection } from "../src/connection/provider";
import { SafeTop } from "../src/design/primitives/safetop";
import { useStill } from "../src/design/primitives/window";
import { ConnectionBanner } from "../src/screens/app-shell/ConnectionNotice";
import { ShellShape } from "../src/screens/app-shell/ShellShape";
import { AlertCountsProvider } from "../src/features/alerts/AlertCountsProvider";
import { PairingsUnreadable } from "../src/screens/app-shell/PairingsUnreadable";
import { ofOneComputer } from "../src/screens/app-shell/PerComputer";
import { useDevicePrefs } from "../src/prefs/store";
import { AppPrefsProvider } from "../src/screens/shared/appPrefs";

function RootNavigation() {
  const { state, computers, unreadable } = useConnection();
  const { colors } = useTheme();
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
      {/* The shell around the places draws the banner of the connection itself. */}
      {segments[0] === "(tabs)" ? null : <ConnectionBanner />}
      <Stack
        screenLayout={ofOneComputer}
        screenOptions={{ headerShown: false, contentStyle: { backgroundColor: colors.background } }}
      >
        <Stack.Protected guard={paired}>
          <Stack.Screen name="(tabs)" />
          <Stack.Screen name="+not-found" />
        </Stack.Protected>
        <Stack.Screen name="pair" options={{ presentation: "modal" }} />
      </Stack>
    </View>
  );
}

function BelowStatusBar() {
  const { isDark, colors } = useTheme();
  // Asked at the start: the first sheet that opens then knows whether it may slide.
  useStill();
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
