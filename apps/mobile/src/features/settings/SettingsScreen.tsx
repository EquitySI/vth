import React, { useEffect, useRef, useState } from "react";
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
import {
  TUTORIAL_FAILED_HINT,
  TUTORIAL_UNPAIRED_HINT,
  buildTutorialUrl,
  openTutorial,
} from "./tutorialLink";

export function SettingsScreen() {
  const router = useRouter();
  const { colors, typography, spacing, mode, setMode } = useTheme();
  const { pairing, server, meResponse, state, recentErrors, transport, unpair } =
    useConnection();

  const [showUnpairConfirm, setShowUnpairConfirm] = useState(false);
  const [copiedDiagnostics, setCopiedDiagnostics] = useState(false);
  const [tutorialFailed, setTutorialFailed] = useState(false);
  const [serverVersionDetails, setServerVersionDetails] = useState<string | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    let mounted = true;
    if (transport && state === "connected") {
      transport
        .run(["version"])
        .then((res) => {
          if (!mounted) return;
          if (res.ok && res.data) {
            const d = res.data as {
              version?: string;
              engine?: string;
              python?: string;
            };
            if (d.version) {
              const fullStr = `v${d.version}${
                d.engine ? ` (engine ${d.engine}, python ${d.python || ""})` : ""
              }`;
              setServerVersionDetails(fullStr);
            }
          }
        })
        .catch(() => {
          // Fall back to server?.version or pairing.serverVersion
        });
    }
    return () => {
      mounted = false;
    };
  }, [transport, state]);

  const badgeInfo = pairing
    ? getEncryptionBadge(pairing.host, pairing.scheme, pairing.fp)
    : null;

  const handleCopyDiagnostics = async () => {
    const diagText = buildDiagnostics({
      appVersion: Application.nativeApplicationVersion || "0.1.0",
      connectionState: state,
      pairing,
      server,
      serverVersion: serverVersionDetails,
      recentErrors,
    });
    await Clipboard.setStringAsync(diagText);
    setCopiedDiagnostics(true);
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    copyTimerRef.current = setTimeout(() => setCopiedDiagnostics(false), 2000);
  };

  const tutorialUrl = buildTutorialUrl(pairing);

  const handleOpenTutorial = async () => {
    const result = await openTutorial(pairing);
    setTutorialFailed(result === "failed");
  };

  const handleConfirmUnpair = async () => {
    setShowUnpairConfirm(false);
    await unpair();
    router.replace("/pair");
  };

  const pairedDateStr = meResponse?.created || pairing?.pairedAt;
  const formattedPairedDate = pairedDateStr
    ? new Date(pairedDateStr).toLocaleString()
    : "—";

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
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-server-name"
              >
                {server?.name || pairing.serverName}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Address:
              </Text>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-endpoint"
              >
                {`${pairing.host}:${pairing.port}`}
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
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-server-version"
              >
                {serverVersionDetails || server?.version || pairing.serverVersion}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Device Name:
              </Text>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-device-name"
              >
                {pairing.deviceName}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Device ID:
              </Text>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-device-id"
              >
                {pairing.deviceId}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Scope:
              </Text>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-scope"
              >
                {meResponse?.scope || "mobile"}
              </Text>
            </View>

            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                Paired Date:
              </Text>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-paired-date"
              >
                {formattedPairedDate}
              </Text>
            </View>
          </>
        ) : (
          <Text style={[typography.body, { color: colors.textSecondary }]}>
            No active pairing
          </Text>
        )}
      </Card>

      {/* Documentation & Tutorial */}
      <Card style={styles.card} testID="settings-docs-card">
        <Text
          style={[
            styles.sectionTitle,
            typography.heading,
            { color: colors.text, marginBottom: spacing.sm },
          ]}
        >
          Documentation & Tutorial
        </Text>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, marginBottom: spacing.sm },
          ]}
          testID="settings-docs-hint"
        >
          {tutorialUrl
            ? tutorialFailed
              ? TUTORIAL_FAILED_HINT
              : "Opens the Web Tutorial served by your PC in the browser."
            : TUTORIAL_UNPAIRED_HINT}
        </Text>
        <Button
          title="Open Web Tutorial / Docs"
          variant="secondary"
          onPress={handleOpenTutorial}
          disabled={!tutorialUrl}
          accessibilityLabel="Open the Web Tutorial and documentation"
          testID="open-tutorial-button"
        />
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
              testID={`theme-button-${t}`}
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
          testID="copy-diagnostics-button"
        />

        <Button
          title="Pair with another PC"
          variant="secondary"
          onPress={() => router.push("/pair")}
          style={{ marginBottom: spacing.sm }}
          testID="pair-another-button"
        />

        <Button
          title="Unpair this phone"
          variant="danger"
          onPress={() => setShowUnpairConfirm(true)}
          testID="unpair-phone-button"
        />
      </Card>

      {/* App Version */}
      <View style={styles.versionContainer}>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, textAlign: "center" },
          ]}
          testID="settings-app-version"
        >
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
