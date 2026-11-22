import React from 'react';
import { View, Text, StyleSheet, useColorScheme, ScrollView, Alert } from 'react-native';
import { useConnection } from '../../context/ConnectionContext';
import { Card, Button, Badge } from '../../components/ui';
import { colors, spacing, typography } from '../../theme/tokens';
import { classifyHost } from '../../api/client';

export default function SettingsScreen() {
  const { connection, server, unpair, isLoading } = useConnection();
  const colorScheme = useColorScheme();
  const theme = colorScheme === 'dark' ? colors.dark : colors.light;

  const handleUnpair = () => {
    Alert.alert(
      'Unpair Phone',
      'Are you sure you want to unpair this phone from the PC server? You will need a new pairing code to reconnect.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Unpair',
          style: 'destructive',
          onPress: () => {
            void unpair();
          },
        },
      ]
    );
  };

  const badgeInfo = connection ? classifyHost(connection.host) : null;

  return (
    <ScrollView style={[styles.container, { backgroundColor: theme.background }]}>
      <Card>
        <Text style={[styles.title, { color: theme.text }]}>Server Connection</Text>

        {connection ? (
          <View style={styles.section}>
            <Text style={[styles.label, { color: theme.textSecondary }]}>Server Name</Text>
            <Text style={[styles.value, { color: theme.text }]}>{connection.serverName}</Text>

            {server?.version && (
              <>
                <Text style={[styles.label, { color: theme.textSecondary }]}>Server Version</Text>
                <Text style={[styles.value, { color: theme.text }]}>{server.version}</Text>
              </>
            )}

            <Text style={[styles.label, { color: theme.textSecondary }]}>Host & Port</Text>
            <View style={styles.row}>
              <Text style={[styles.value, { color: theme.text }]}>
                {connection.host}:{connection.port}
              </Text>
              {badgeInfo && (
                <Badge
                  label={badgeInfo.label}
                  variant={badgeInfo.encrypted ? 'success' : 'warning'}
                  size="sm"
                />
              )}
            </View>

            <Text style={[styles.label, { color: theme.textSecondary }]}>Device ID</Text>
            <Text style={[styles.codeValue, { color: theme.textSecondary }]}>
              {connection.deviceId}
            </Text>

            <View style={styles.actionContainer}>
              <Button
                title="Unpair This Phone"
                onPress={handleUnpair}
                variant="danger"
                loading={isLoading}
              />
            </View>
          </View>
        ) : (
          <Text style={[styles.placeholder, { color: theme.textSecondary }]}>
            No active server pairing.
          </Text>
        )}
      </Card>

      <Card>
        <Text style={[styles.title, { color: theme.text }]}>About</Text>
        <Text style={[styles.label, { color: theme.textSecondary }]}>Client Version</Text>
        <Text style={[styles.value, { color: theme.text }]}>0.1.0</Text>
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    padding: spacing.md,
  },
  title: {
    ...typography.heading,
    marginBottom: spacing.sm,
  },
  section: {
    marginTop: spacing.xs,
  },
  label: {
    ...typography.caption,
    marginTop: spacing.sm,
  },
  value: {
    ...typography.body,
    fontWeight: '500',
    marginTop: 2,
  },
  codeValue: {
    ...typography.code,
    fontSize: 12,
    marginTop: 2,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: 2,
  },
  actionContainer: {
    marginTop: spacing.lg,
  },
  placeholder: {
    ...typography.body,
    marginTop: spacing.sm,
  },
});
