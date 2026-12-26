import { Platform } from "react-native";
import { Button, Card, Notice, Stack, Text } from "../../design/primitives";
import type { AppInstallOutcome, BrowserReason, OtaOutcome, ReleaseState } from "../../features/settings/updateControl";
import { ReleaseNotes } from "./UpdateCard";
import type { AppUpdate } from "./useAppUpdate";

// The update of this app: a check, what was found, and the install. Android's own installer asks before it installs.

const RELEASE: Readonly<Record<ReleaseState, { tone: "success" | "info" | "warning"; title: string }>> = {
  update_available: { tone: "info", title: "A new version of the app is published" },
  up_to_date: { tone: "success", title: "The app is up to date" },
  no_release: { tone: "info", title: "No release is published yet" },
  rate_limited: { tone: "warning", title: "Too many checks for now. Try again later." },
  offline: { tone: "warning", title: "The releases did not answer. Check the internet connection and try again." },
  error: { tone: "warning", title: "The newest release could not be read. Try again later." },
};

const OPENED = "The release page is open in the browser.";
const DOWNLOAD_OPENED = "The download is open in the browser.";
const BROWSER: Readonly<Record<BrowserReason, string>> = {
  ios: `${OPENED} Install the new version from there.`,
  other_platform: OPENED,
  expo_go: DOWNLOAD_OPENED,
  no_apk: `This release has no download for Android yet. ${OPENED}`,
  unverified: `The download could not be verified, so nothing was installed. ${OPENED}`,
  native_unavailable: DOWNLOAD_OPENED,
  download_failed: `The download in the app failed. ${DOWNLOAD_OPENED}`,
  installer_failed: `The installer of this device did not open. ${DOWNLOAD_OPENED}`,
};

const OTA: Readonly<Record<OtaOutcome, { tone: "info" | "danger"; title: string }>> = {
  reloading: { tone: "info", title: "The small update is here. The app restarts." },
  nothing_new: { tone: "info", title: "There is no small update any more" },
  failed: { tone: "danger", title: "The small update was not installed" },
};

function installWords(outcome: AppInstallOutcome): { tone: "info" | "danger"; title: string } {
  switch (outcome.kind) {
    case "installer_opened":
      return { tone: "info", title: "The download is verified. Confirm the install on this device." };
    case "browser_opened":
      return { tone: "info", title: BROWSER[outcome.reason] };
    case "failed":
      return { tone: "danger", title: outcome.reason === "checksum_mismatch" ? "The download is not the published one. Nothing was installed." : "The browser could not be opened" };
  }
}

export function AppUpdateCard({ busy, check, outcome, onCheck, onInstall, onOta }: AppUpdate) {
  const found = check ? RELEASE[check.release] : null;
  const newer = check?.release === "update_available" ? check.latestVersion : null;
  const said = outcome === null ? null : outcome.of === "ota" ? OTA[outcome.result] : installWords(outcome.result);
  const off = (what: typeof busy) => busy !== null && busy !== what;
  return (
    <Card title="Update this app" padding={3}>
      <Stack gap={3}>
        {found ? (
          <Notice tone={found.tone} title={found.title}>
            {check?.latestVersion ? `The newest release is ${check.latestVersion}.` : null}
          </Notice>
        ) : (
          <Text tone="muted">Looks at the published releases when you ask for it, never by itself.</Text>
        )}
        {check?.ota === "available" ? <Text>A small update can be installed without a download from the release page.</Text> : null}
        {check?.ota === "error" ? <Text tone="muted">Whether there is a small update could not be read.</Text> : null}
        {newer && check ? <ReleaseNotes notes={check.notes} version={newer} /> : null}
        <Stack direction="row" gap={2} wrap>
          <Button variant="secondary" icon="refresh" label="Check for a new app" busy={busy === "check"} disabled={off("check")} onPress={onCheck} />
          {check?.ota === "available" ? <Button label="Install and restart the app" busy={busy === "ota"} disabled={off("ota")} onPress={onOta} /> : null}
          {newer ? (
            <Button icon="download" label={Platform.OS === "android" ? "Download and install the app" : "Open the release page"} busy={busy === "install"} disabled={off("install")} onPress={onInstall} />
          ) : null}
        </Stack>
        {said ? <Notice tone={said.tone} title={said.title} /> : null}
      </Stack>
    </Card>
  );
}
