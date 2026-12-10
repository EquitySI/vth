import React from "react";
import { View } from "react-native";
import { Stack, Redirect, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ThemeProvider, useTheme } from "../src/theme/ThemeProvider";
import { I18nProvider, useI18n } from "../src/i18n";
import { ConnectionProvider, useConnection } from "../src/connection/provider";
import { ConnectionBanner } from "../src/connection/ConnectionBanner";
import { Loading } from "../src/components/Loading";
import { AlertCountsProvider } from "../src/features/alerts/AlertCountsProvider";

function RootNavigation() {
  const { state } = useConnection();
  const { isDark, colors } = useTheme();
  const { t } = useI18n();
  const segments = useSegments();

  if (state === "checking") {
    return <Loading title={t.tabs.connecting} />;
  }

  const isPairRoute = segments[0] === "pair";
  if (state === "unpaired" && !isPairRoute) {
    return <Redirect href="/pair" />;
  }

  return (
    <View style={{ flex: 1, backgroundColor: colors.background }}>
      <StatusBar style={isDark ? "light" : "dark"} />
      <ConnectionBanner />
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

export default function RootLayout() {
  return (
    <I18nProvider>
      <ThemeProvider>
        <ConnectionProvider>
          <AlertCountsProvider>
            <RootNavigation />
          </AlertCountsProvider>
        </ConnectionProvider>
      </ThemeProvider>
    </I18nProvider>
  );
}
