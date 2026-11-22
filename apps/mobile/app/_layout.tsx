import React from "react";
import { Stack, Redirect, useSegments } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { ThemeProvider, useTheme } from "../src/theme/ThemeProvider";
import { ConnectionProvider, useConnection } from "../src/connection/provider";
import { Loading } from "../src/components/Loading";

function RootNavigation() {
  const { state } = useConnection();
  const { isDark, colors } = useTheme();
  const segments = useSegments();

  if (state === "checking") {
    return <Loading title="Connecting..." />;
  }

  const isPairRoute = segments[0] === "pair";
  if (state === "unpaired" && !isPairRoute) {
    return <Redirect href="/pair" />;
  }

  return (
    <>
      <StatusBar style={isDark ? "light" : "dark"} />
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
            title: "Alphas",
          }}
        />
        <Stack.Screen
          name="alphas/[name]"
          options={{
            headerShown: true,
            title: "Alpha Detail",
          }}
        />
        <Stack.Screen
          name="datasets/index"
          options={{
            headerShown: true,
            title: "Datasets",
          }}
        />
        <Stack.Screen
          name="datasets/[id]"
          options={{
            headerShown: true,
            title: "Dataset Detail",
          }}
        />
      </Stack>
    </>
  );
}

export default function RootLayout() {
  return (
    <ThemeProvider>
      <ConnectionProvider>
        <RootNavigation />
      </ConnectionProvider>
    </ThemeProvider>
  );
}
