import React from "react";
import { View } from "react-native";
import { Stack, Redirect, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ThemeProvider, useTheme } from "../src/theme/ThemeProvider";
import { I18nProvider, useI18n } from "../src/i18n";
import { ConnectionProvider, useConnection } from "../src/connection/provider";
import { ConnectionBanner } from "../src/connection/ConnectionBanner";
import { SafeTop } from "../src/design/primitives/safetop";
import { ShellShape } from "../src/screens/app-shell/ShellShape";
import { AlertCountsProvider } from "../src/features/alerts/AlertCountsProvider";

function RootNavigation() {
  const { state } = useConnection();
  const { colors } = useTheme();
  const { t } = useI18n();
  const segments = useSegments();

  // The shape of the shell, not a spinner, while the connection is checked (Spec 16 section 17.6).
  if (state === "checking") {
    return <ShellShape />;
  }

  const isPairRoute = segments[0] === "pair";
  if (state === "unpaired" && !isPairRoute) {
    return <Redirect href="/pair" />;
  }

  return (
    <View style={{ flex: 1, backgroundColor: colors.background }}>
      {/* The shell draws its own banner on the tabs; the screens outside them keep this one. */}
      {segments[0] === "(tabs)" ? null : <ConnectionBanner />}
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
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen
          name="pair"
          options={{
            headerShown: false,
            presentation: "modal",
          }}
        />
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
        <ConnectionProvider>
          <AlertCountsProvider>
            <BelowStatusBar />
          </AlertCountsProvider>
        </ConnectionProvider>
      </ThemeProvider>
    </I18nProvider>
  );
}
