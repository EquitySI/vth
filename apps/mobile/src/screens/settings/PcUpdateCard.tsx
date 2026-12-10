import { useRef, useState } from "react";
import { Button, Card, ProgressBar, Stack } from "../../design/primitives";
import type { Transport } from "../../api/transport";
import { useI18n, type Translations } from "../../i18n";
import {
  checkPcUpdate,
  describePcUpdateError,
  installPcUpdate,
  type PcUpdateFailure,
  type PcUpdateProgress,
  type PcUpdateResult,
  type PcUpdateStatus,
} from "../../features/settings/updateControl";
import { ReleaseNotes, UpdateLine } from "./UpdateLine";
import { useMountedRef } from "./useMounted";

// "Update the PC" (Spec 30 section 6.10.10): the app asks the paired PC to check and to install, with
// `update check --force` and `update install --force --ndjson`. Nothing is asked until the person presses a
// button. It stays mounted while the connection drops, so a running install and its result are not lost; the
// caller keys it by pairing.

function failureText(t: Translations, step: "check" | "install", failure: PcUpdateFailure): string {
  if (failure.kind === "unsupported") return t.updates.pcUnsupported;
  if (failure.kind === "connection") {
    return step === "check" ? t.updates.pcCheckConnectionLost : t.updates.pcInstallConnectionLost;
  }
  return step === "check" ? t.updates.pcCheckFailed(failure.message) : t.updates.pcInstallFailed(failure.message);
}

function stageText(t: Translations, stage: string): string {
  const stages: Record<string, string> = t.updates.pcStages;
  return stages[stage] ?? stage;
}

function resultText(t: Translations, result: PcUpdateResult): string {
  if (result.updated) return t.updates.pcInstalled(result.version);
  if (result.install_mode === "frozen_sidecar") return t.updates.pcFrozenHint;
  if (result.install_mode === "editable_git") return t.updates.pcEditableHint;
  return t.updates.pcNotUpdated(result.message);
}

export interface PcUpdateCardProps {
  transport: Transport;
  connected: boolean;
  /** The newer version a check found, or null when it found none. */
  onLatest?: ((version: string | null) => void) | undefined;
}

export function PcUpdateCard({ transport, connected, onLatest }: PcUpdateCardProps) {
  const { t } = useI18n();
  const mounted = useMountedRef();
  const busyRef = useRef(false);

  const [busy, setBusy] = useState<"check" | "install" | null>(null);
  const [status, setStatus] = useState<PcUpdateStatus | null>(null);
  const [progress, setProgress] = useState<PcUpdateProgress | null>(null);
  const [result, setResult] = useState<PcUpdateResult | null>(null);
  const [failure, setFailure] = useState<{ step: "check" | "install"; failure: PcUpdateFailure } | null>(null);

  const handleCheck = async () => {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy("check");
    setStatus(null);
    setResult(null);
    setFailure(null);
    try {
      const next = await checkPcUpdate(transport);
      if (mounted.current) {
        setStatus(next);
        onLatest?.(next.update_available ? next.latest_version : null);
      }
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
      if (mounted.current) {
        setResult(next);
        if (next.updated) onLatest?.(null);
      }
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
    <Card title={t.updates.pcTitle} padding={3}>
      <Stack gap={3}>
        {status ? (
          <Stack gap={1}>
            <UpdateLine>{t.updates.pcCurrentVersion(status.current_version)}</UpdateLine>
            {status.latest_version ? <UpdateLine>{t.updates.pcLatestVersion(status.latest_version)}</UpdateLine> : null}
            <UpdateLine>{t.updates.pcInstallMode(status.install_mode)}</UpdateLine>
            <UpdateLine>
              {status.latest_version === null
                ? t.updates.pcNoRelease
                : status.update_available
                  ? t.updates.pcUpdateAvailable
                  : t.updates.pcUpToDate}
            </UpdateLine>
            {modeHint && status.update_available && !result ? <UpdateLine tone="muted">{modeHint}</UpdateLine> : null}
            <ReleaseNotes notes={status.notes || ""} />
          </Stack>
        ) : null}

        <Stack direction="row" gap={2} wrap>
          <Button
            variant="secondary"
            icon="refresh"
            label={t.updates.pcCheckButton}
            busy={busy === "check"}
            disabled={!connected || busy === "install"}
            onPress={handleCheck}
          />
          {status?.update_available && !result?.updated ? (
            <Button
              icon="download"
              label={t.updates.pcInstallButton}
              busy={busy === "install"}
              disabled={!connected || busy === "check"}
              onPress={handleInstall}
            />
          ) : null}
        </Stack>

        {busy === "install" ? (
          <Stack gap={1}>
            <ProgressBar label={t.updates.pcInstallButton} value={progress ? Math.min(1, Math.max(0, progress.percent / 100)) : undefined} />
            <UpdateLine>
              {progress
                ? `${stageText(t, progress.stage)} ${Math.round(progress.percent)}% ${progress.label}`.trim()
                : t.updates.pcStages.starting}
            </UpdateLine>
          </Stack>
        ) : null}
        {result ? <UpdateLine>{resultText(t, result)}</UpdateLine> : null}
        {result?.restart_required ? <UpdateLine tone="danger">{t.updates.pcRestartRequired}</UpdateLine> : null}
        {failure ? <UpdateLine tone="danger">{failureText(t, failure.step, failure.failure)}</UpdateLine> : null}
      </Stack>
    </Card>
  );
}
