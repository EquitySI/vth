import type { SettingsView as SettingsData, UpdateInfo } from "../../design/contract/settings";
import { Badge, Button, Card, Heading, KeyValue, Notice, ProgressBar, Stack, Text } from "../../design/primitives";
import { ErrorNotice } from "./ErrorNotice";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import type { SettingsActions } from "./SettingsActions";
import { MODE_TEXT, RESTART_APP_TEXT, RESTART_TEXT, canInstall, newerOf, type SettingsUi, type UpdateFlow } from "./settings";

// "Update the PC" (Spec 16 row 33, section 18.28): the version that runs, a check, and the install of the
// newest published release with its progress and result. A failed check keeps the version visible. On the desktop
// the check and the install are the app's own (`desktop_app`), so the card is the app's update too.

/** What the card and its question can do: the PC's Settings and the About page of the app below 1 024 px hand these down. */
export type UpdateActions = Pick<SettingsActions, "onCheck" | "onAskInstall" | "onInstall" | "onCloseDialog" | "onRefresh" | "onRestart">;

/** How this vth was installed, when a check has said so. */
function modeOf(flow: UpdateFlow, loaded: UpdateInfo | null): UpdateInfo["install_mode"] | null {
  if (flow.step === "checked" || flow.step === "installing" || flow.step === "install-failed") {
    return flow.info.install_mode;
  }
  return loaded?.install_mode ?? null;
}

export function UpdateCard({
  data,
  ui,
  actions,
  headingLevel = 2,
}: {
  data: SettingsData;
  ui: SettingsUi;
  actions: UpdateActions;
  headingLevel?: 2 | 3 | undefined;
}) {
  const flow = ui.update;
  const mode = modeOf(flow, data.update);
  return (
    <Card title="Update the PC" headingLevel={headingLevel} padding={3} fill>
      <Stack gap={3}>
        <KeyValue
          columns="auto"
          items={[
            { label: flow.step === "installed" ? "Running version" : "Version", value: data.version.version },
            { label: "Engine", value: data.version.engine },
            { label: "Python", value: data.version.python },
            ...(mode ? [{ label: "Installed as", value: MODE_TEXT[mode] }] : []),
          ]}
        />
        <Flow flow={flow} actions={actions} />
      </Stack>
    </Card>
  );
}

function CheckButton({ label = "Check for updates", actions, busy = false }: { label?: string; actions: UpdateActions; busy?: boolean }) {
  return <Button variant="secondary" icon="refresh" label={label} busy={busy} onPress={actions.onCheck} />;
}

function Flow({ flow, actions }: { flow: UpdateFlow; actions: UpdateActions }) {
  switch (flow.step) {
    case "idle":
      return (
        <Stack gap={3}>
          <Text tone="muted">Ask the PC whether a newer release is published.</Text>
          <Stack direction="row" gap={2} wrap>
            <CheckButton actions={actions} />
          </Stack>
        </Stack>
      );
    case "checking":
      return (
        <Stack gap={3}>
          <ProgressBar label="Checking for updates" />
          <Text tone="muted" announce>
            Asking for the newest published release...
          </Text>
          <Stack direction="row" gap={2} wrap>
            <CheckButton label="Checking..." busy actions={actions} />
          </Stack>
        </Stack>
      );
    case "checked":
      return <Checked info={flow.info} actions={actions} />;
    case "check-failed":
      return (
        <Stack gap={3}>
          <ErrorNotice title="The update check failed" error={flow.error} onRetry={actions.onCheck} />
          <Text tone="muted">The version that runs is shown above.</Text>
        </Stack>
      );
    case "installing":
      return <Installing flow={flow} />;
    case "elsewhere":
      return (
        <Stack gap={3}>
          <Notice tone="info" icon="refresh" title="An update is installing on the PC">
            {flow.message ?? "The PC is installing a release."}
          </Notice>
          <Text tone="muted">It was started from another window or device. This page does not follow it by itself.</Text>
          <Stack direction="row" gap={2} wrap>
            <Button variant="secondary" icon="refresh" label="Refresh" onPress={actions.onRefresh} />
          </Stack>
        </Stack>
      );
    case "installed": {
      const app = flow.result.restart_app === true;
      return (
        <Stack gap={3}>
          <Notice tone="success" title="Update installed">
            {`${flow.result.message}. ${app ? RESTART_APP_TEXT : RESTART_TEXT}`}
          </Notice>
          <Stack direction="row" gap={2} wrap>
            {app && actions.onRestart ? <Button variant="primary" icon="refresh" label="Restart the app" onPress={actions.onRestart} /> : null}
            <CheckButton label="Check again" actions={actions} />
          </Stack>
        </Stack>
      );
    }
    case "install-failed":
      return (
        <Stack gap={3}>
          <Notice
            tone="danger"
            title="The update was not installed"
            action={{ label: "Check again", onPress: actions.onCheck, variant: "secondary" }}
          >
            {flow.error.message}
          </Notice>
          <Text tone="muted">The version that runs is the one above.</Text>
        </Stack>
      );
  }
}

function Checked({ info, actions }: { info: UpdateInfo; actions: UpdateActions }) {
  const now = useNow();
  const newer = newerOf(info);
  if (!newer) {
    return (
      <Stack gap={3}>
        <Notice tone="success" title="You have the newest release">
          {`${info.current_version} is the newest published release.`}
        </Notice>
        <Stack direction="row" gap={2} wrap>
          <CheckButton label="Check again" actions={actions} />
        </Stack>
      </Stack>
    );
  }
  const published = info.published_at ? `Published ${formatAgo(info.published_at, now)}. ` : "";
  return (
    <Stack gap={3}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Badge label={`Update available: ${newer}`} tone="info" icon="arrowUp" />
      </Stack>
      {info.install_mode === "pip_wheel" || info.install_mode === "desktop_app" ? (
        <Text tone="muted">{`${published}It replaces ${info.current_version}.`}</Text>
      ) : info.install_mode === "editable_git" ? (
        <Notice tone="info" icon="terminal" title="Updated with git, not from here">
          {`${published}This vth runs from a source checkout, so update it with git in its folder.`}
        </Notice>
      ) : (
        <Notice tone="info" icon="monitor" title="The desktop app updates this build">
          {`${published}This vth is the desktop app's bundled build; the app replaces it, not this page.`}
        </Notice>
      )}
      <Notes notes={info.notes} version={newer} />
      <Stack direction="row" gap={2} wrap>
        {canInstall(info) ? (
          <Button variant="primary" icon="download" label={`Install ${newer}`} popup="dialog" onPress={actions.onAskInstall} />
        ) : null}
        <CheckButton label="Check again" actions={actions} />
      </Stack>
    </Stack>
  );
}

function Notes({ notes, version }: { notes: string; version: string }) {
  const lines = notes.split("\n").filter((line) => line.trim() !== "");
  if (lines.length === 0) {
    return null;
  }
  return (
    <Stack gap={1}>
      <Heading level={3}>{`What is new in ${version}`}</Heading>
      {lines.map((line, index) => (
        <Text key={`${index}:${line}`}>{line}</Text>
      ))}
    </Stack>
  );
}

function Installing({ flow }: { flow: Extract<UpdateFlow, { step: "installing" }> }) {
  const version = flow.info.latest_version ?? "the release";
  const percent = flow.percent;
  return (
    <Notice tone="info" icon="download" title={`Installing ${version}`}>
      <Stack gap={2}>
        <ProgressBar label={`Installing ${version}`} value={percent === null ? undefined : percent / 100} />
        <Text>{`${flow.message ?? "Starting the install..."}${percent === null ? "" : ` (${percent} %)`}`}</Text>
        <Text size="sm" tone="muted">
          Keep this page open until the result is shown.
        </Text>
      </Stack>
    </Notice>
  );
}
