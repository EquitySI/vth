import React, { useEffect, useRef, useState } from "react";
import { Platform, View, Text, ScrollView, StyleSheet } from "react-native";
import { useRouter } from "expo-router";
import * as Application from "expo-application";
import * as Clipboard from "expo-clipboard";
import { useTheme, type ThemeMode } from "../../theme/ThemeProvider";
import { useI18n, SUPPORTED_LOCALES, type Translations } from "../../i18n";
import { useConnection } from "../../connection/provider";
import type { Transport } from "../../api/transport";
import { getEncryptionBadge } from "../../connection/address";
import { Card } from "../../components/Card";
import { Badge } from "../../components/Badge";
import { Button } from "../../components/Button";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { buildDiagnostics } from "./diagnostics";
import {
  buildTutorialUrl,
  openTutorial,
} from "./tutorialLink";
import {
  applyOtaUpdate,
  checkAppUpdate,
  checkPcUpdate,
  describePcUpdateError,
  getCurrentAppVersion,
  installAppUpdate,
  installPcUpdate,
  type AppInstallOutcome,
  type AppUpdateCheck,
  type OtaOutcome,
  type PcUpdateFailure,
  type PcUpdateProgress,
  type PcUpdateResult,
  type PcUpdateStatus,
  type ReleaseState,
} from "./updateControl";

const MAX_NOTES_LINES = 12;

function useMountedRef() {
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  return mounted;
}

/** One line of update status text. */
function UpdateLine({
  children,
  tone = "text",
  testID,
}: {
  children: React.ReactNode;
  tone?: "text" | "textSecondary" | "danger";
  testID?: string;
}) {
  const { colors, typography, spacing } = useTheme();
  return (
    <Text
      style={[typography.caption, { color: colors[tone], marginBottom: spacing.xs }]}
      testID={testID}
    >
      {children}
    </Text>
  );
}

function ReleaseNotes({ notes, testID }: { notes: string; testID: string }) {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  if (!notes.trim()) return null;
  return (
    <View style={{ marginBottom: spacing.sm }}>
      <UpdateLine tone="textSecondary">{t.updates.releaseNotes}</UpdateLine>
      <Text
        style={[typography.caption, { color: colors.text }]}
        numberOfLines={MAX_NOTES_LINES}
        testID={testID}
      >
        {notes.trim()}
      </Text>
    </View>
  );
}

function releaseText(t: Translations, release: ReleaseState): string {
  const texts: Record<ReleaseState, string> = {
    update_available: t.updates.appUpdateAvailable,
    up_to_date: t.updates.appUpToDate,
    no_release: t.updates.appNoRelease,
    rate_limited: t.updates.appRateLimited,
    offline: t.updates.appOffline,
    error: t.updates.appCheckFailed,
  };
  return texts[release];
}

function installOutcomeText(t: Translations, outcome: AppInstallOutcome): string {
  if (outcome.kind === "installer_opened") return t.updates.installerOpened;
  if (outcome.kind === "browser_opened") return t.updates.browserOpened[outcome.reason];
  return outcome.reason === "checksum_mismatch"
    ? t.updates.checksumMismatch
    : t.updates.openFailed;
}

function otaOutcomeText(t: Translations, outcome: OtaOutcome): string {
  if (outcome === "reloading") return t.updates.otaReloading;
  return outcome === "nothing_new" ? t.updates.otaNothingNew : t.updates.otaFailed;
}

/** Update of the app on this phone: newest GitHub release and, when enabled, OTA. */
function AppUpdateCard() {
  const { colors, typography, spacing } = useTheme();
  const { t } = useI18n();
  const mounted = useMountedRef();
  const busyRef = useRef(false);

  const [busy, setBusy] = useState<"check" | "install" | "ota" | null>(null);
  const [check, setCheck] = useState<AppUpdateCheck | null>(null);
  const [installOutcome, setInstallOutcome] = useState<AppInstallOutcome | null>(null);
  const [otaOutcome, setOtaOutcome] = useState<OtaOutcome | null>(null);

  // One action at a time; the functions of updateControl never throw.
  const runExclusive = async <T,>(
    action: "check" | "install" | "ota",
    work: () => Promise<T>,
    done: (value: T) => void
  ) => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(action);
    setInstallOutcome(null);
    setOtaOutcome(null);
    try {
      const value = await work();
      if (mounted.current) done(value);
    } finally {
      busyRef.current = false;
      if (mounted.current) setBusy(null);
    }
  };

  const handleCheck = () => {
    if (!busyRef.current) setCheck(null);
    return runExclusive("check", () => checkAppUpdate(), setCheck);
  };

  const installFailed = installOutcome?.kind === "failed";

  return (
    <Card style={styles.card} testID="settings-app-update-card">
      <Text
        style={[
          styles.sectionTitle,
          typography.heading,
          { color: colors.text, marginBottom: spacing.sm },
        ]}
      >
        {t.updates.appTitle}
      </Text>
      <UpdateLine tone="textSecondary" testID="app-update-current">
        {t.updates.appInstalledVersion(check?.currentVersion ?? getCurrentAppVersion())}
      </UpdateLine>

      {check ? (
        <>
          {check.latestVersion ? (
            <UpdateLine testID="app-update-latest">
              {t.updates.appLatestVersion(check.latestVersion)}
            </UpdateLine>
          ) : null}
          <UpdateLine testID="app-update-status">{releaseText(t, check.release)}</UpdateLine>
          {check.ota === "available" ? (
            <UpdateLine testID="app-update-ota-status">{t.updates.otaAvailable}</UpdateLine>
          ) : null}
          {check.ota === "error" ? (
            <UpdateLine tone="textSecondary" testID="app-update-ota-status">
              {t.updates.otaCheckFailed}
            </UpdateLine>
          ) : null}
          {check.release === "update_available" ? (
            <ReleaseNotes notes={check.notes} testID="app-update-notes" />
          ) : null}
        </>
      ) : null}

      <Button
        title={t.updates.appCheckButton}
        variant="secondary"
        onPress={handleCheck}
        loading={busy === "check"}
        disabled={busy !== null && busy !== "check"}
        accessibilityLabel={t.updates.appCheckButton}
        testID="app-update-check-button"
      />

      {check?.ota === "available" ? (
        <Button
          title={t.updates.otaInstallButton}
          onPress={() => runExclusive("ota", () => applyOtaUpdate(), setOtaOutcome)}
          loading={busy === "ota"}
          disabled={busy !== null && busy !== "ota"}
          style={{ marginTop: spacing.sm }}
          testID="app-update-ota-button"
        />
      ) : null}

      {check?.release === "update_available" ? (
        <Button
          title={
            Platform.OS === "android"
              ? t.updates.apkInstallButton
              : t.updates.openReleaseButton
          }
          onPress={() =>
            runExclusive("install", () => installAppUpdate(check), setInstallOutcome)
          }
          loading={busy === "install"}
          disabled={busy !== null && busy !== "install"}
          style={{ marginTop: spacing.sm }}
          testID="app-update-install-button"
        />
      ) : null}

      {installOutcome ? (
        <View style={{ marginTop: spacing.sm }}>
          <UpdateLine
            tone={installFailed ? "danger" : "textSecondary"}
            testID="app-update-install-result"
          >
            {installOutcomeText(t, installOutcome)}
          </UpdateLine>
        </View>
      ) : null}
      {otaOutcome ? (
        <View style={{ marginTop: spacing.sm }}>
          <UpdateLine
            tone={otaOutcome === "failed" ? "danger" : "textSecondary"}
            testID="app-update-ota-result"
          >
            {otaOutcomeText(t, otaOutcome)}
          </UpdateLine>
        </View>
      ) : null}
    </Card>
  );
}

function pcFailureText(
  t: Translations,
  step: "check" | "install",
  failure: PcUpdateFailure
): string {
  if (failure.kind === "unsupported") return t.updates.pcUnsupported;
  if (failure.kind === "connection") {
    return step === "check"
      ? t.updates.pcCheckConnectionLost
      : t.updates.pcInstallConnectionLost;
  }
  return step === "check"
    ? t.updates.pcCheckFailed(failure.message)
    : t.updates.pcInstallFailed(failure.message);
}

function pcStageText(t: Translations, stage: string): string {
  const stages: Record<string, string> = t.updates.pcStages;
  return stages[stage] ?? stage;
}

function pcResultText(t: Translations, result: PcUpdateResult): string {
  if (result.updated) return t.updates.pcInstalled(result.version);
  if (result.install_mode === "frozen_sidecar") return t.updates.pcFrozenHint;
  if (result.install_mode === "editable_git") return t.updates.pcEditableHint;
  return t.updates.pcNotUpdated(result.message);
}

/**
 * Update of the server on the paired PC. It stays mounted while the connection drops, so that a
 * running install and its result are not lost; the caller keys it by pairing.
 */
function PcUpdateSection({
  transport,
  connected,
}: {
  transport: Transport;
  connected: boolean;
}) {
  const { colors, spacing } = useTheme();
  const { t } = useI18n();
  const mounted = useMountedRef();
  const busyRef = useRef(false);

  const [busy, setBusy] = useState<"check" | "install" | null>(null);
  const [status, setStatus] = useState<PcUpdateStatus | null>(null);
  const [progress, setProgress] = useState<PcUpdateProgress | null>(null);
  const [result, setResult] = useState<PcUpdateResult | null>(null);
  const [failure, setFailure] = useState<{
    step: "check" | "install";
    failure: PcUpdateFailure;
  } | null>(null);

  const handleCheck = async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy("check");
    setStatus(null);
    setResult(null);
    setFailure(null);
    try {
      const next = await checkPcUpdate(transport);
      if (mounted.current) setStatus(next);
    } catch (err) {
      if (mounted.current) {
        setFailure({ step: "check", failure: describePcUpdateError(err) });
      }
    } finally {
      busyRef.current = false;
      if (mounted.current) setBusy(null);
    }
  };

  const handleInstall = async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy("install");
    setProgress(null);
    setResult(null);
    setFailure(null);
    try {
      const next = await installPcUpdate(transport, (event) => {
        if (mounted.current) setProgress(event);
      });
      if (mounted.current) setResult(next);
    } catch (err) {
      if (mounted.current) {
        setFailure({ step: "install", failure: describePcUpdateError(err) });
      }
    } finally {
      busyRef.current = false;
      if (mounted.current) setBusy(null);
    }
  };

  if (!connected && busy === null && !status && !result && !failure) return null;

  const modeHint =
    status?.install_mode === "frozen_sidecar"
      ? t.updates.pcFrozenHint
      : status?.install_mode === "editable_git"
      ? t.updates.pcEditableHint
      : null;

  return (
    <View
      style={[styles.pcUpdate, { borderTopColor: colors.border, marginTop: spacing.sm }]}
      testID="pc-update-section"
    >
      <UpdateLine tone="textSecondary">{t.updates.pcTitle}</UpdateLine>

      {status ? (
        <>
          <UpdateLine testID="pc-update-current">
            {t.updates.pcCurrentVersion(status.current_version)}
          </UpdateLine>
          {status.latest_version ? (
            <UpdateLine testID="pc-update-latest">
              {t.updates.pcLatestVersion(status.latest_version)}
            </UpdateLine>
          ) : null}
          <UpdateLine testID="pc-update-mode">
            {t.updates.pcInstallMode(status.install_mode)}
          </UpdateLine>
          <UpdateLine testID="pc-update-status">
            {status.latest_version === null
              ? t.updates.pcNoRelease
              : status.update_available
              ? t.updates.pcUpdateAvailable
              : t.updates.pcUpToDate}
          </UpdateLine>
          {modeHint && status.update_available && !result ? (
            <UpdateLine tone="textSecondary" testID="pc-update-mode-hint">
              {modeHint}
            </UpdateLine>
          ) : null}
          <ReleaseNotes notes={status.notes || ""} testID="pc-update-notes" />
        </>
      ) : null}

      <Button
        title={t.updates.pcCheckButton}
        variant="secondary"
        onPress={handleCheck}
        loading={busy === "check"}
        disabled={!connected || busy === "install"}
        accessibilityLabel={t.updates.pcCheckButton}
        testID="pc-update-check-button"
      />

      {status?.update_available && !result?.updated ? (
        <Button
          title={t.updates.pcInstallButton}
          onPress={handleInstall}
          loading={busy === "install"}
          disabled={!connected || busy === "check"}
          accessibilityLabel={t.updates.pcInstallButton}
          style={{ marginTop: spacing.sm }}
          testID="pc-update-install-button"
        />
      ) : null}

      <View style={{ marginTop: spacing.sm }}>
        {busy === "install" ? (
          <UpdateLine testID="pc-update-progress">
            {progress
              ? `${pcStageText(t, progress.stage)} ${Math.round(progress.percent)}% ${progress.label}`.trim()
              : t.updates.pcStages.starting}
          </UpdateLine>
        ) : null}
        {result ? (
          <UpdateLine testID="pc-update-result">{pcResultText(t, result)}</UpdateLine>
        ) : null}
        {result?.restart_required ? (
          <UpdateLine tone="danger" testID="pc-update-restart">
            {t.updates.pcRestartRequired}
          </UpdateLine>
        ) : null}
        {failure ? (
          <UpdateLine tone="danger" testID="pc-update-error">
            {pcFailureText(t, failure.step, failure.failure)}
          </UpdateLine>
        ) : null}
      </View>
    </View>
  );
}

export function SettingsScreen() {
  const router = useRouter();
  const { colors, typography, spacing, mode, setMode } = useTheme();
  const { locale, setLocale, t } = useI18n();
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
          {t.settings.serverConnection}
        </Text>
        {pairing ? (
          <>
            <View style={styles.row}>
              <Text style={[typography.caption, { color: colors.textSecondary }]}>
                {t.settings.serverName}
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
                {t.settings.address}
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
                  {t.settings.encryption}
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
                {t.settings.serverVersion}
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
                {t.settings.deviceName}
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
                {t.settings.deviceId}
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
                {t.settings.scope}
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
                {t.settings.pairedDate}
              </Text>
              <Text
                style={[typography.body, { color: colors.text, fontWeight: "600" }]}
                testID="settings-paired-date"
              >
                {formattedPairedDate}
              </Text>
            </View>

            {transport ? (
              <PcUpdateSection
                key={`${pairing.host}:${pairing.port}:${pairing.deviceId}`}
                transport={transport}
                connected={state === "connected"}
              />
            ) : null}
          </>
        ) : (
          <Text style={[typography.body, { color: colors.textSecondary }]}>
            {t.settings.noActivePairing}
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
          {t.settings.docsTitle}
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
              ? t.settings.docsHintFailed
              : t.settings.docsHintPaired
            : t.settings.docsHintUnpaired}
        </Text>
        <Button
          title={t.settings.openTutorialButton}
          variant="secondary"
          onPress={handleOpenTutorial}
          disabled={!tutorialUrl}
          accessibilityLabel={t.settings.openTutorialA11y}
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
          {t.settings.appearanceTitle}
        </Text>
        <View style={styles.themeSelector}>
          {(["system", "light", "dark"] as ThemeMode[]).map((themeMode) => {
            const label =
              themeMode === "system"
                ? t.settings.themeSystem
                : themeMode === "light"
                ? t.settings.themeLight
                : t.settings.themeDark;
            return (
              <Button
                key={themeMode}
                title={label}
                variant={mode === themeMode ? "primary" : "secondary"}
                onPress={() => setMode(themeMode)}
                style={{ flex: 1, marginHorizontal: 4 }}
                testID={`theme-button-${themeMode}`}
              />
            );
          })}
        </View>
      </Card>

      {/* Language Card */}
      <Card style={styles.card} testID="settings-language-card">
        <Text
          style={[
            styles.sectionTitle,
            typography.heading,
            { color: colors.text, marginBottom: spacing.xs },
          ]}
        >
          {t.settings.languageTitle}
        </Text>
        <Text
          style={[
            typography.caption,
            { color: colors.textSecondary, marginBottom: spacing.sm },
          ]}
        >
          {t.settings.languageHint}
        </Text>
        <View style={styles.themeSelector}>
          {SUPPORTED_LOCALES.map((loc) => (
            <Button
              key={loc}
              title={loc === "en" ? t.settings.languageEn : t.settings.languageVi}
              variant={locale === loc ? "primary" : "secondary"}
              onPress={() => setLocale(loc)}
              style={{ flex: 1, marginHorizontal: 4 }}
              testID={`language-button-${loc}`}
            />
          ))}
        </View>
      </Card>

      {/* Mobile app update */}
      <AppUpdateCard />

      {/* Diagnostics & Actions */}
      <Card style={styles.card}>
        <Text
          style={[
            styles.sectionTitle,
            typography.heading,
            { color: colors.text, marginBottom: spacing.sm },
          ]}
        >
          {t.settings.actionsTitle}
        </Text>

        <Button
          title={copiedDiagnostics ? t.settings.diagnosticsCopied : t.settings.copyDiagnostics}
          variant="outline"
          onPress={handleCopyDiagnostics}
          style={{ marginBottom: spacing.sm }}
          testID="copy-diagnostics-button"
        />

        <Button
          title={t.settings.pairAnotherPc}
          variant="secondary"
          onPress={() => router.push("/pair")}
          style={{ marginBottom: spacing.sm }}
          testID="pair-another-button"
        />

        <Button
          title={t.settings.unpairPhone}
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
          {t.settings.appVersion(Application.nativeApplicationVersion || "0.1.0")}
        </Text>
      </View>

      <ConfirmDialog
        visible={showUnpairConfirm}
        title={t.settings.unpairConfirmTitle}
        message={t.settings.unpairConfirmMessage}
        confirmText={t.settings.unpairConfirmButton}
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
  pcUpdate: {
    borderTopWidth: StyleSheet.hairlineWidth,
    paddingTop: 8,
  },
  versionContainer: {
    paddingVertical: 16,
  },
});
