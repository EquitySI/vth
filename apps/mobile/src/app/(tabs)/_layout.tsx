import React from 'react';
import { Tabs } from 'expo-router';
import { useColorScheme, Text } from 'react-native';
import { colors } from '../../theme/tokens';

function TabIcon({ name, focused }: { name: string; focused: boolean }) {
  // Simple textual or symbol icon placeholder to keep dependencies zero-weight
  const symbols: Record<string, string> = {
    Home: '⌂',
    Runs: '▶',
    Paper: '⚡',
    Chat: '💬',
    Settings: '⚙',
  };
  return (
    <Text style={{ fontSize: 18, opacity: focused ? 1 : 0.6 }}>
      {symbols[name] || '•'}
    </Text>
  );
}

export default function TabsLayout() {
  const colorScheme = useColorScheme();
  const theme = colorScheme === 'dark' ? colors.dark : colors.light;

  return (
    <Tabs
      screenOptions={{
        headerShown: true,
        headerStyle: {
          backgroundColor: theme.surface,
        },
        headerTintColor: theme.text,
        tabBarStyle: {
          backgroundColor: theme.surface,
          borderTopColor: theme.border,
        },
        tabBarActiveTintColor: theme.primary,
        tabBarInactiveTintColor: theme.textSecondary,
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: 'Home',
          tabBarLabel: 'Home',
          tabBarIcon: ({ focused }) => <TabIcon name="Home" focused={focused} />,
        }}
      />
      <Tabs.Screen
        name="runs"
        options={{
          title: 'Runs',
          tabBarLabel: 'Runs',
          tabBarIcon: ({ focused }) => <TabIcon name="Runs" focused={focused} />,
        }}
      />
      <Tabs.Screen
        name="paper"
        options={{
          title: 'Paper Trading',
          tabBarLabel: 'Paper',
          tabBarIcon: ({ focused }) => <TabIcon name="Paper" focused={focused} />,
        }}
      />
      <Tabs.Screen
        name="chat"
        options={{
          title: 'Agent Chat',
          tabBarLabel: 'Chat',
          tabBarIcon: ({ focused }) => <TabIcon name="Chat" focused={focused} />,
        }}
      />
      <Tabs.Screen
        name="settings"
        options={{
          title: 'Settings',
          tabBarLabel: 'Settings',
          tabBarIcon: ({ focused }) => <TabIcon name="Settings" focused={focused} />,
        }}
      />
    </Tabs>
  );
}
