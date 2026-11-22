import React, { useEffect } from 'react';
import { Stack, useRouter, useSegments } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useColorScheme } from 'react-native';
import { ConnectionProvider, useConnection } from '../context/ConnectionContext';

function NavigationGuard() {
  const { status, isLoading } = useConnection();
  const segments = useSegments();
  const router = useRouter();

  useEffect(() => {
    if (isLoading) return;
    const inPair = segments[0] === 'pair';
    if (status === 'unauthorized' && !inPair) {
      router.replace('/pair');
    } else if (status === 'connected' && inPair) {
      router.replace('/(tabs)');
    }
  }, [status, isLoading, segments, router]);

  return null;
}

export default function RootLayout() {
  const colorScheme = useColorScheme();

  return (
    <ConnectionProvider>
      <StatusBar style={colorScheme === 'dark' ? 'light' : 'dark'} />
      <NavigationGuard />
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen name="pair" options={{ headerShown: false, presentation: 'modal' }} />
      </Stack>
    </ConnectionProvider>
  );
}
