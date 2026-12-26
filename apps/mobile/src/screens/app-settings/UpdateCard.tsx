import type { UpdateFlow, UpdateInfo, VersionInfo } from "../../design/contract/settings";
import { Badge, Button, Card, Dialog, Heading, KeyValue, Notice, ProgressBar, Stack, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { ELSEWHERE, MODE_TEXT, RESTART_TEXT, canInstall, checkFailure, installEnd, installFailure, newerOf, stageText } from "./update";
import type { ComputerUpdate } from "./useComputerUpdate";

// "Update the PC" (Spec 16 section 18.28): the version that runs there, a check, and the install of the newest published
// release with its progress and its result. A failed check keeps the version on the page.

export interface UpdateCardProps extends ComputerUpdate {
  version: VersionInfo;
  /** The computer answers: without it nothing can be asked of it. */
  connected: boolean;
}

export function UpdateCard({ version, connected, ...update }: UpdateCardProps) {
  const { flow } = update;
  const info = flow.step === "checked" || flow.step === "installing" ? flow.info : null;
  return (
    <Card title="Update the PC" padding={3}>
      <Stack gap={3}>
        <KeyValue
          columns={1}
          items={[
            { label: flow.step === "ended" && flow.result.updated ? "Running version" : "Version", value: version.version },
            { label: "Engine", value: version.engine },
            { label: "Python", value: version.python },
            ...(info ? [{ label: "Installed as", value: MODE_TEXT[info.install_mode] }] : []),
          ]}
        />
        <Flow flow={flow} off={!connected} onCheck={update.onCheck} onAskInstall={update.onAskInstall} />
      </Stack>
      {update.asking && flow.step === "checked" ? <InstallDialog info={flow.info} running={version.version} onClose={update.onCloseDialog} onInstall={update.onInstall} /> : null}
    </Card>
  );
}

type FlowProps = Pick<ComputerUpdate, "onCheck" | "onAskInstall"> & { off: boolean };

function CheckButton({ label = "Check for updates", busy = false, off, onCheck }: { label?: string; busy?: boolean; off: boolean; onCheck: () => void }) {
  return (
    <Stack direction="row" gap={2} wrap>
      <Button variant="secondary" icon="refresh" label={label} busy={busy} disabled={off} onPress={onCheck} />
    </Stack>
  );
}

function Flow({ flow, off, onCheck, onAskInstall }: FlowProps & { flow: UpdateFlow }) {
  switch (flow.step) {
    case "idle":
      return (
        <>
          <Text tone="muted">Ask the PC whether a newer release is published.</Text>
          <CheckButton off={off} onCheck={onCheck} />
        </>
      );
    case "checking":
      return (
        <>
          <ProgressBar label="Checking for updates" />
          <Text tone="muted" announce>
            Asking for the newest published release...
          </Text>
          <CheckButton label="Checking..." busy off={off} onCheck={onCheck} />
        </>
      );
    case "checked":
      return <Checked info={flow.info} off={off} onCheck={onCheck} onAskInstall={onAskInstall} />;
    case "check-failed":
      return (
        <>
          <Notice tone="danger" title="The update check failed" action={off ? undefined : { label: "Try again", onPress: onCheck }}>
            {checkFailure(flow.failure)}
          </Notice>
          <Text tone="muted">The version that runs is shown above.</Text>
        </>
      );
    case "installing": {
      const version = flow.info.latest_version ?? "the release";
      const { progress } = flow;
      return (
        <Notice tone="info" icon="download" title={`Installing ${version}`}>
          <Stack gap={2}>
            <ProgressBar label={`Installing ${version}`} value={progress ? Math.min(1, Math.max(0, progress.percent / 100)) : undefined} />
            <Text announce>{progress ? `${stageText(progress.stage)} (${Math.round(progress.percent)} %)` : "Starting the install..."}</Text>
            <Text size="sm" tone="muted">
              Keep this page open until the result is shown.
            </Text>
          </Stack>
        </Notice>
      );
    }
    case "ended": {
      const { tone, title, text } = installEnd(flow.result);
      return (
        <>
          <Notice tone={tone} title={title}>
            {text}
          </Notice>
          <CheckButton label="Check again" off={off} onCheck={onCheck} />
        </>
      );
    }
    case "install-failed": {
      const { title, text } = installFailure(flow.failure);
      return (
        <>
          <Notice tone={flow.failure.kind === "connection" ? "warning" : "danger"} title={title}>
            {text}
          </Notice>
          <CheckButton label="Check again" off={off} onCheck={onCheck} />
        </>
      );
    }
  }
}

function Checked({ info, off, onCheck, onAskInstall }: FlowProps & { info: UpdateInfo }) {
  const now = useNow();
  const newer = newerOf(info);
  if (newer === null) {
    return (
      <>
        <Notice tone={info.latest_version === null ? "info" : "success"} title={info.latest_version === null ? "No release is published yet" : "You have the newest release"}>
          {info.latest_version === null ? null : `${info.current_version} is the newest published release.`}
        </Notice>
        <CheckButton label="Check again" off={off} onCheck={onCheck} />
      </>
    );
  }
  const elsewhere = ELSEWHERE[info.install_mode];
  return (
    <>
      <Stack direction="row" wrap>
        <Badge label={`Update available: ${newer}`} tone="info" icon="arrowUp" />
      </Stack>
      {info.published_at ? <Text tone="muted">{`Published ${formatAgo(info.published_at, now)}`}</Text> : null}
      {elsewhere ? (
        <Notice tone="info" title={elsewhere.title}>
          {elsewhere.text}
        </Notice>
      ) : (
        <Text tone="muted">{`It replaces ${info.current_version}.`}</Text>
      )}
      <ReleaseNotes notes={info.notes} version={newer} />
      <Stack direction="row" gap={2} wrap>
        {canInstall(info) ? <Button variant="primary" icon="download" label={`Install ${newer}`} popup="dialog" disabled={off} onPress={onAskInstall} /> : null}
        <Button variant="secondary" icon="refresh" label="Check again" disabled={off} onPress={onCheck} />
      </Stack>
    </>
  );
}

export function ReleaseNotes({ notes, version }: { notes: string; version: string }) {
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

function InstallDialog({ info, running, onClose, onInstall }: { info: UpdateInfo; running: string; onClose: () => void; onInstall: () => void }) {
  const version = newerOf(info) ?? "the release";
  return (
    <Dialog
      title={`Install ${version}?`}
      icon="download"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={onClose} />
          <Button variant="primary" label={`Install ${version}`} onPress={onInstall} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{`The PC downloads ${version}, checks its signature and its checksum, and installs it over ${running}.`}</Text>
        <Text tone="muted">{`Nothing is installed unless the checks pass. ${RESTART_TEXT}`}</Text>
      </Stack>
    </Dialog>
  );
}
