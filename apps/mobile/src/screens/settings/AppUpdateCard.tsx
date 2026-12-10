import { useRef, useState, type ReactNode } from "react";
import { Platform } from "react-native";
import { Button, Card, Stack } from "../../design/primitives";
import { useI18n, type Translations } from "../../i18n";
import {
  applyOtaUpdate,
  checkAppUpdate,
  getCurrentAppVersion,
  installAppUpdate,
  type AppInstallOutcome,
  type AppUpdateCheck,
  type OtaOutcome,
  type ReleaseState,
} from "../../features/settings/updateControl";
import { ReleaseNotes, UpdateLine } from "./UpdateLine";
import { useMountedRef } from "./useMounted";

// The update of this app on the phone (Spec 30 section 6.10.10): the newest GitHub release and, when the build
// has it, an OTA update. The only request it sends is `GET api.github.com/repos/<repo>/releases/latest`, and
// only when the person presses the button; an APK is downloaded from the release's own assets and checked
// against SHA256SUMS-mobile.txt before the installer opens.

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
  return outcome.reason === "checksum_mismatch" ? t.updates.checksumMismatch : t.updates.openFailed;
}

function otaOutcomeText(t: Translations, outcome: OtaOutcome): string {
  if (outcome === "reloading") return t.updates.otaReloading;
  return outcome === "nothing_new" ? t.updates.otaNothingNew : t.updates.otaFailed;
}

export interface AppUpdateCardProps {
  /** The newer version a check found, or null when it found none. */
  onLatest?: ((version: string | null) => void) | undefined;
}

export function AppUpdateCard({ onLatest }: AppUpdateCardProps) {
  const { t } = useI18n();
  const mounted = useMountedRef();
  const busyRef = useRef(false);

  const [busy, setBusy] = useState<"check" | "install" | "ota" | null>(null);
  const [check, setCheck] = useState<AppUpdateCheck | null>(null);
  const [installOutcome, setInstallOutcome] = useState<AppInstallOutcome | null>(null);
  const [otaOutcome, setOtaOutcome] = useState<OtaOutcome | null>(null);

  // One action at a time; the functions of updateControl never throw.
  const runExclusive = async <T,>(action: "check" | "install" | "ota", work: () => Promise<T>, done: (value: T) => void) => {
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
    return runExclusive("check", () => checkAppUpdate(), (next) => {
      setCheck(next);
      onLatest?.(next.release === "update_available" ? next.latestVersion : null);
    });
  };

  const body: ReactNode[] = [];
  if (check) {
    if (check.latestVersion) body.push(<UpdateLine key="latest">{t.updates.appLatestVersion(check.latestVersion)}</UpdateLine>);
    body.push(<UpdateLine key="status">{releaseText(t, check.release)}</UpdateLine>);
    if (check.ota === "available") body.push(<UpdateLine key="ota">{t.updates.otaAvailable}</UpdateLine>);
    if (check.ota === "error") {
      body.push(
        <UpdateLine key="ota" tone="muted">
          {t.updates.otaCheckFailed}
        </UpdateLine>,
      );
    }
    if (check.release === "update_available") body.push(<ReleaseNotes key="notes" notes={check.notes} />);
  }

  return (
    <Card title={t.updates.appTitle} padding={3}>
      <Stack gap={3}>
        <Stack gap={1}>
          <UpdateLine tone="muted">{t.updates.appInstalledVersion(check?.currentVersion ?? getCurrentAppVersion())}</UpdateLine>
          {body}
        </Stack>
        <Stack direction="row" gap={2} wrap>
          <Button
            variant="secondary"
            icon="refresh"
            label={t.updates.appCheckButton}
            busy={busy === "check"}
            disabled={busy !== null && busy !== "check"}
            onPress={handleCheck}
          />
          {check?.ota === "available" ? (
            <Button
              label={t.updates.otaInstallButton}
              busy={busy === "ota"}
              disabled={busy !== null && busy !== "ota"}
              onPress={() => runExclusive("ota", () => applyOtaUpdate(), setOtaOutcome)}
            />
          ) : null}
          {check?.release === "update_available" ? (
            <Button
              icon="download"
              label={Platform.OS === "android" ? t.updates.apkInstallButton : t.updates.openReleaseButton}
              busy={busy === "install"}
              disabled={busy !== null && busy !== "install"}
              onPress={() => runExclusive("install", () => installAppUpdate(check), setInstallOutcome)}
            />
          ) : null}
        </Stack>
        {installOutcome ? (
          <UpdateLine tone={installOutcome.kind === "failed" ? "danger" : "muted"}>
            {installOutcomeText(t, installOutcome)}
          </UpdateLine>
        ) : null}
        {otaOutcome ? (
          <UpdateLine tone={otaOutcome === "failed" ? "danger" : "muted"}>{otaOutcomeText(t, otaOutcome)}</UpdateLine>
        ) : null}
      </Stack>
    </Card>
  );
}
