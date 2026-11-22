import React, { useState, useMemo } from 'react';
import {
  View,
  Text,
  TextInput,
  StyleSheet,
  useColorScheme,
  ScrollView,
  KeyboardAvoidingView,
  Platform,
} from 'react-native';
import { useRouter } from 'expo-router';
import { useConnection } from '../context/ConnectionContext';
import { Card, Button, Badge, ErrorState } from '../components/ui';
import { classifyHost } from '../api/client';
import { colors, spacing, typography } from '../theme/tokens';

export default function PairScreen() {
  const router = useRouter();
  const { pair, isLoading } = useConnection();
  const colorScheme = useColorScheme();
  const theme = colorScheme === 'dark' ? colors.dark : colors.light;

  const [host, setHost] = useState('127.0.0.1');
  const [port, setPort] = useState('8765');
  const [code, setCode] = useState('');
  const [deviceName, setDeviceName] = useState('');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const badgeInfo = useMemo(() => classifyHost(host), [host]);

  const handlePair = async () => {
    if (!host.trim()) {
      setErrorMsg('Please enter the server host IP or address');
      return;
    }
    const parsedPort = parseInt(port.trim(), 10);
    if (isNaN(parsedPort) || parsedPort <= 0 || parsedPort > 65535) {
      setErrorMsg('Please enter a valid port number (1-65535)');
      return;
    }
    if (!code.trim()) {
      setErrorMsg('Please enter the pairing code generated on your PC');
      return;
    }

    setErrorMsg(null);
    try {
      await pair(host.trim(), parsedPort, code.trim(), deviceName.trim());
      router.replace('/(tabs)');
    } catch (err: any) {
      setErrorMsg(err.message || 'Pairing failed');
    }
  };

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      style={{ flex: 1 }}
    >
      <ScrollView
        contentContainerStyle={[styles.container, { backgroundColor: theme.background }]}
      >
        <View style={styles.header}>
          <Text style={[styles.title, { color: theme.text }]}>Pair with PC</Text>
          <Text style={[styles.subtitle, { color: theme.textSecondary }]}>
            Connect this phone as a remote companion to your VectorTrading workspace.
          </Text>
        </View>

        <Card>
          <Text style={[styles.fieldLabel, { color: theme.textSecondary }]}>
            PC Server Host / IP
          </Text>
          <TextInput
            value={host}
            onChangeText={setHost}
            placeholder="127.0.0.1 or 100.64.x.y"
            placeholderTextColor={theme.textSecondary}
            autoCapitalize="none"
            autoCorrect={false}
            style={[
              styles.input,
              {
                backgroundColor: theme.surfaceSubtle,
                color: theme.text,
                borderColor: theme.border,
              },
            ]}
          />

          <View style={styles.badgeRow}>
            <Text style={[styles.caption, { color: theme.textSecondary }]}>
              Transport Security:
            </Text>
            <Badge
              label={badgeInfo.label}
              variant={badgeInfo.encrypted ? 'success' : 'warning'}
              size="sm"
            />
          </View>
          <Text style={[styles.badgeDesc, { color: theme.textSecondary }]}>
            {badgeInfo.description}
          </Text>

          <Text style={[styles.fieldLabel, { color: theme.textSecondary }]}>Port</Text>
          <TextInput
            value={port}
            onChangeText={setPort}
            placeholder="8765"
            placeholderTextColor={theme.textSecondary}
            keyboardType="numeric"
            style={[
              styles.input,
              {
                backgroundColor: theme.surfaceSubtle,
                color: theme.text,
                borderColor: theme.border,
              },
            ]}
          />

          <Text style={[styles.fieldLabel, { color: theme.textSecondary }]}>
            Pairing Code (from PC: pbt remote pair)
          </Text>
          <TextInput
            value={code}
            onChangeText={setCode}
            placeholder="ABCD-EFGH"
            placeholderTextColor={theme.textSecondary}
            autoCapitalize="characters"
            autoCorrect={false}
            style={[
              styles.input,
              styles.codeInput,
              {
                backgroundColor: theme.surfaceSubtle,
                color: theme.text,
                borderColor: theme.border,
              },
            ]}
          />

          <Text style={[styles.fieldLabel, { color: theme.textSecondary }]}>
            Device Name (optional)
          </Text>
          <TextInput
            value={deviceName}
            onChangeText={setDeviceName}
            placeholder="e.g. My Phone"
            placeholderTextColor={theme.textSecondary}
            style={[
              styles.input,
              {
                backgroundColor: theme.surfaceSubtle,
                color: theme.text,
                borderColor: theme.border,
              },
            ]}
          />

          {errorMsg && (
            <ErrorState
              title="Pairing Error"
              message={errorMsg}
              style={{ marginVertical: spacing.sm }}
            />
          )}

          <Button
            title="Pair Device"
            onPress={handlePair}
            loading={isLoading}
            style={{ marginTop: spacing.md }}
          />
        </Card>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  container: {
    flexGrow: 1,
    padding: spacing.md,
    justifyContent: 'center',
  },
  header: {
    marginBottom: spacing.md,
    alignItems: 'center',
  },
  title: {
    ...typography.title,
    marginBottom: spacing.xs,
  },
  subtitle: {
    ...typography.body,
    textAlign: 'center',
    lineHeight: 20,
    maxWidth: 320,
  },
  fieldLabel: {
    ...typography.caption,
    fontWeight: '600',
    marginTop: spacing.sm,
    marginBottom: 4,
  },
  input: {
    height: 44,
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: spacing.sm + 4,
    fontSize: 15,
  },
  codeInput: {
    fontSize: 18,
    letterSpacing: 2,
    fontWeight: '700',
    fontFamily: Platform.OS === 'ios' ? 'Menlo' : 'monospace',
  },
  badgeRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginTop: spacing.xs + 2,
  },
  badgeDesc: {
    fontSize: 11,
    marginTop: 2,
    marginBottom: spacing.xs,
  },
  caption: {
    ...typography.caption,
  },
});
