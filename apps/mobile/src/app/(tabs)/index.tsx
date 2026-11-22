import React from 'react';
import { View, Text, StyleSheet, useColorScheme, ScrollView } from 'react-native';
import { useConnection } from '../../context/ConnectionContext';
import { Card, Badge, Loading } from '../../components/ui';
import { colors, spacing, typography } from '../../theme/tokens';
import { classifyHost } from '../../api/client';

export default function HomeScreen() {
  const { status, connection, server, isLoading } = useConnection();
  const colorScheme = useColorScheme();
  const theme = colorScheme === 'dark' ? colors.dark : colors.light;

  if (isLoading) {
    return (
      <View style={[styles.centered, { backgroundColor: theme.background }]}>
        <Loading message="Connecting to server..." />
      </View>
    );
  }

  const badgeInfo = connection ? classifyHost(connection.host) : null;

  return (
    <ScrollView style={[styles.container, { backgroundColor: theme.background }]}>
      <Card>
        <View style={styles.headerRow}>
          <Text style={[styles.cardTitle, { color: theme.text }]}>Remote Status</Text>
          <Badge
            label={status.toUpperCase()}
            variant={status === 'connected' ? 'success' : 'warning'}
            size="sm"
          />
        </View>

        {server && (
          <View style={styles.infoBlock}>
            <Text style={[styles.label, { color: theme.textSecondary }]}>Server Name</Text>
            <Text style={[styles.value, { color: theme.text }]}>{server.name}</Text>

            <Text style={[styles.label, { color: theme.textSecondary }]}>Version</Text>
            <Text style={[styles.value, { color: theme.text }]}>{server.version}</Text>
          </View>
        )}

        {connection && badgeInfo && (
          <View style={styles.infoBlock}>
            <Text style={[styles.label, { color: theme.textSecondary }]}>Host</Text>
            <View style={styles.hostRow}>
              <Text style={[styles.value, { color: theme.text }]}>
                {connection.host}:{connection.port}
              </Text>
              <Badge
                label={badgeInfo.label}
                variant={badgeInfo.encrypted ? 'success' : 'warning'}
                size="sm"
              />
            </View>
          </View>
        )}
      </Card>

      <Card>
        <Text style={[styles.cardTitle, { color: theme.text }]}>Overview</Text>
        <Text style={[styles.placeholderText, { color: theme.textSecondary }]}>
          Workspace remote connected. Run history, live paper trading status, and agent chats will appear here.
        </Text>
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    padding: spacing.md,
  },
  centered: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
  headerRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: spacing.sm,
  },
  cardTitle: {
    ...typography.heading,
  },
  infoBlock: {
    marginTop: spacing.sm,
  },
  label: {
    ...typography.caption,
    marginTop: spacing.xs,
  },
  value: {
    ...typography.body,
    fontWeight: '500',
  },
  hostRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: 2,
  },
  placeholderText: {
    ...typography.body,
    marginTop: spacing.sm,
    lineHeight: 22,
  },
});
