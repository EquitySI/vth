import { useCallback, useEffect, useRef, useState } from "react";
import * as Application from "expo-application";
import * as Clipboard from "expo-clipboard";
import { useRouter } from "expo-router";
import { getEncryptionBadge } from "../../connection/address";
import { useConnection } from "../../connection/provider";
import { buildDiagnostics } from "../../features/settings/diagnostics";
import { buildTutorialUrl, openTutorial } from "../../features/settings/tutorialLink";
import { useI18n } from "../../i18n";
import { useTheme } from "../../theme/ThemeProvider";
import { useUpdateNotice } from "../app-shell/updateNotice";
import { AppUpdateCard } from "./AppUpdateCard";
import { PcUpdateCard } from "./PcUpdateCard";
import { SettingsView, type DeviceData } from "./SettingsView";

// S-31: Settings. Holds what the screen needs from the connection, the display choices of this device and the
// three actions. It sends nothing by itself: the version line of the PC is one `version` call to the paired PC,
// the updates are asked for only when the person presses their button.

export function Settings() {
  const router = useRouter();
  const { mode, setMode } = useTheme();
  const { locale, setLocale } = useI18n();
  const { pairing, server, meResponse, state, recentErrors, transport, computer, forget } = useConnection();
  const notice = useUpdateNotice();

  const [showUnpairConfirm, setShowUnpairConfirm] = useState(false);
  const [copiedDiagnostics, setCopiedDiagnostics] = useState(false);
  const [tutorialFailed, setTutorialFailed] = useState(false);
  const [serverVersionDetails, setServerVersionDetails] = useState<string | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // The newer version a check found, of the PC or of this app: the system menu names it.
  const pcLatest = useRef<string | null>(null);
  const appLatest = useRef<string | null>(null);
  const report = notice.report;
  const reportLatest = useCallback(() => report(pcLatest.current ?? appLatest.current), [report]);
  const onPcLatest = useCallback(
    (version: string | null) => {
      pcLatest.current = version;
      reportLatest();
    },
    [reportLatest],
  );
  const onAppLatest = useCallback(
    (version: string | null) => {
      appLatest.current = version;
      reportLatest();
    },
    [reportLatest],
  );

  // What one PC's check found is forgotten when the phone pairs with another.
  const pairKey = pairing ? `${pairing.host}:${pairing.port}:${pairing.deviceId}` : null;
  const lastPairKey = useRef(pairKey);
  useEffect(() => {
    if (lastPairKey.current !== pairKey) {
      lastPairKey.current = pairKey;
      pcLatest.current = null;
      reportLatest();
    }
  }, [pairKey, reportLatest]);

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
            const d = res.data as { version?: string; engine?: string; python?: string };
            if (d.version) {
              setServerVersionDetails(
                `v${d.version}${d.engine ? ` (engine ${d.engine}, python ${d.python || ""})` : ""}`,
              );
            }
          }
        })
        .catch(() => {
          // Fall back to the version the pairing saved.
        });
    }
    return () => {
      mounted = false;
    };
  }, [transport, state]);

  const appVersion = Application.nativeApplicationVersion || "0.1.0";

  const handleCopyDiagnostics = async () => {
    const text = buildDiagnostics({
      appVersion,
      connectionState: state,
      pairing,
      server,
      serverVersion: serverVersionDetails,
      recentErrors,
    });
    await Clipboard.setStringAsync(text);
    setCopiedDiagnostics(true);
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
    copyTimerRef.current = setTimeout(() => setCopiedDiagnostics(false), 2000);
  };

  const handleOpenTutorial = async () => {
    const result = await openTutorial(pairing);
    setTutorialFailed(result === "failed");
  };

  const handleConfirmUnpair = async () => {
    setShowUnpairConfirm(false);
    if (computer) await forget(computer);
    router.replace("/pair");
  };

  const pairedAt = meResponse?.created || pairing?.pairedAt;
  const device: DeviceData | null = pairing
    ? {
        serverName: server?.name || pairing.serverName,
        endpoint: `${pairing.host}:${pairing.port}`,
        network: (() => {
          const info = getEncryptionBadge(pairing.host, pairing.scheme, pairing.fp);
          return { badge: info.badge, subtitle: info.subtitle, color: info.color };
        })(),
        serverVersion: serverVersionDetails || server?.version || pairing.serverVersion,
        deviceName: pairing.deviceName,
        deviceId: pairing.deviceId,
        scope: meResponse?.scope || "mobile",
        paired: pairedAt ? new Date(pairedAt).toLocaleString() : "—",
      }
    : null;

  return (
    <SettingsView
      device={device}
      appVersion={appVersion}
      theme={mode}
      onTheme={setMode}
      locale={locale}
      onLocale={setLocale}
      tutorial={{
        available: buildTutorialUrl(pairing) !== null,
        failed: tutorialFailed,
        onOpen: handleOpenTutorial,
      }}
      copied={copiedDiagnostics}
      onCopyDiagnostics={handleCopyDiagnostics}
      onPairAnother={() => router.push("/pair")}
      unpairOpen={showUnpairConfirm}
      onAskUnpair={() => setShowUnpairConfirm(true)}
      onCancelUnpair={() => setShowUnpairConfirm(false)}
      onUnpair={handleConfirmUnpair}
      pcUpdate={
        pairing && transport ? (
          <PcUpdateCard
            key={pairKey}
            transport={transport}
            connected={state === "connected"}
            onLatest={onPcLatest}
          />
        ) : null
      }
      appUpdate={<AppUpdateCard onLatest={onAppLatest} />}
    />
  );
}
