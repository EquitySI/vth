import React, { useState } from "react";
import { View, Text, ScrollView, StyleSheet } from "react-native";
import { useRouter } from "expo-router";
import * as Application from "expo-application";
import * as Clipboard from "expo-clipboard";
import { useTheme, type ThemeMode } from "../../theme/ThemeProvider";
import { useConnection } from "../../connection/provider";
import { getEncryptionBadge } from "../../connection/address";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { buildDiagnostics } from "./diagnostics";

export function SettingsScreen() {
  const router = useRouter();
  const { colors, typography, spacing, mode, setMode } = useTheme();
  const { pairing, server, state, unpair } = useConnection();

  const [showUnpairConfirm, setShowUnpairConfirm] = useState(false);
  const [copiedDiagnostics, setCopiedDiagnostics] = useState(false);

  const badgeInfo = pairing
    ? getEncryptionBadge(pairing.host, pairing.scheme, pairing.fp)
    : null;

  const handleCopyDiagnostics = async () => {
    const diagText = buildDiagnostics({
      appVersion: Application.nativeApplicationVersion || "0.1.0",
      connectionState: state,
      pairing,
      server,
    });
    await Clipboard.setStringAsync(diagText);
    setCopiedDiagnostics(true);
    setTimeout(() => setCopiedDiagnostics(false), 2000);
  };

  const handleConfirmUnpair = async () => {
    setShowUnpairConfirm(false);
    await unpair();
    router.replace("/pair");
  };

  return (
    <ScrollView
      style={[styles.container, { backgroundColor: colors.background }]}
      contentContainerStyle={[styles.content, { padding: spacing.md }]}
    >
      {/* Server Info Card */}
      <Card style={styles.card}>
        <Text
          style={[
            styles.sectionTitle,
            typography.heading,
            { color: colors.text, marginBottom: spacing.sm },
          ]}
        >
          Server Connection
        </Text>
        {pairing ? (
          <>
            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Server Name:
              </Text>
              <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                {server?.name || pairing.serverName}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Address:
              </Text>
              <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                {pairing.host}:{pairing.port}
              </Text>
            </View>

            {badgeInfo ? (
              <View style={[styles.row, { alignItems: "center" }]}>
                <Text style={[typography.caption, { color: colors.textSecondary }]}>
                  Encryption:
                </Text>
                <Badge
                  label={badgeInfo.badge}
                  subtitle={badgeInfo.subtitle}
                  color={badgeInfo.color}
                />
              </View>
            ) : null}

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Server Version:
              </Text>
              <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                {server?.version || pairing.serverVersion}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Device ID:
              </Text>
              <Text style={[typography.body, { color: colors.text, fontWeight: "600" }]}>
                {pairing.deviceId}
              </Text>
            </View>
          </>
        ) : (
          <Text style={[typography.body, { color: colors.textSecondary }]}>
            No active pairing
          </Text>
        )}
      </Card>

      {/* Theme Card */}
      <Card style={styles.card}>
        <Text
          style={[
            styles.sectionTitle,
            typography.heading,
            { color: colors.text, marginBottom: spacing.sm },
          ]}
        >
          Appearance
        </Text>
        <View style={styles.themeSelector}>
          {(["system", "light", "dark"] as ThemeMode[]).map((t) => (
            <Button
              key={t}
              title={t.charAt(0).toUpperCase() + t.slice(1)}
              variant={mode === t ? "primary" : "secondary"}
              onPress={() => setMode(t)}
              style={{ flex: 1, marginHorizontal: 4 }}
            />
          ))}
        </View>
      </Card>

      {/* Diagnostics & Actions */}
      <Card style={styles.card}>
        <Text
          style={[
            styles.sectionTitle,
            typography.heading,
            { color: colors.text, marginBottom: spacing.sm },
          ]}
        >
          Actions
        </Text>

        <Button
          title={copiedDiagnostics ? "Diagnostics Copied!" : "Copy Diagnostics"}
          variant="outline"
          onPress={handleCopyDiagnostics}
          style={{ marginBottom: spacing.sm }}
        />

        <Button
          title="Pair with another PC"
          variant="secondary"
          onPress={() => router.push("/pair")}
          style={{ marginBottom: spacing.sm }}
        />

        <Button
          title="Unpair this phone"
          variant="danger"
          onPress={() => setShowUnpairConfirm(true)}
        />
      </Card>

      {/* App Version */}
      <View style={styles.versionContainer}>
        <Text style={[typography.caption, { color: colors.textSecondary, textAlign: "center" }]}>
          VectorTrading Mobile v{Application.nativeApplicationVersion || "0.1.0"}
        </Text>
      </View>

      <ConfirmDialog
        visible={showUnpairConfirm}
        title="Unpair this phone"
        message="Are you sure you want to unpair from this server? You will need to enter a new pairing code on the PC to reconnect."
        confirmText="Unpair"
        isDestructive
        onConfirm={handleConfirmUnpair}
        onCancel={() => setShowUnpairConfirm(false)}
      />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
  },
  card: {
    padding: 16,
    marginBottom: 12,
  },
  sectionTitle: {
    textAlign: "left",
  },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 6,
  },
  themeSelector: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginTop: 8,
  },
  versionContainer: {
    paddingVertical: 16,
  },
});
