import type { RemoteDevice } from "../../design/contract/devices";
import {
  Badge,
  Button,
  Dialog,
  Grid,
  KeyValue,
  Notice,
  Stack,
  Text,
  TextField,
} from "../../design/primitives";
import { AllowList, } from "../workers/parts";
import { useNow } from "../shared/clock";
import { formatAgo, formatDate, plural } from "../shared/format";
import {
  KIND_WORDS,
  NAME_MAX,
  ONLY_AT_MAIN,
  PLATFORM_WORDS,
  SCOPE_WORDS,
  refusedLine,
  idleExpiresIn,
  nameProblem,
  readOnly,
  scopeOf,
  kindOfPlatform,
} from "./devices";
import type { DevicesViewProps } from "./DevicesView";

// The one dialog of Devices: a device's details, Revoke and Rename.

export function Question(props: DevicesViewProps) {
  const { state, ui } = props;
  const dialog = ui.dialog;
  if (!dialog || !state.data) {
    return null;
  }
  const device = state.data.devices.find((candidate) => candidate.id === dialog.id);
  const name = device?.name ?? "this device";
  const noun = device ? KIND_WORDS[kindOfPlatform(device.platform)].noun : "device";
  if (dialog.kind === "detail") {
    return device ? <Detail {...props} device={device} /> : null;
  }
  if (dialog.kind === "revoke") {
    return (
      <Dialog
        title={`Revoke ${name}?`}
        tone="danger"
        icon="alert"
        onClose={props.onClose}
        actions={
          <>
            <Button variant="secondary" label="Keep it" onPress={props.onClose} />
            <Button variant="danger" label="Revoke device" busy={ui.busy === "revoke"} onPress={props.onConfirm} />
          </>
        }
      >
        <Stack gap={2}>
          <Text>
            It is signed out on its next request, and anything it is running stops within 2 s. This cannot be
            undone.
          </Text>
          <Text weight="medium">Revoking ends its streams and the links it made.</Text>
          <Text tone="muted">{`To use the ${noun} again, pair it with a new code.`}</Text>
        </Stack>
      </Dialog>
    );
  }
  const problem = dialog.problem ?? (dialog.name === device?.name ? undefined : (nameProblem(dialog.name) ?? undefined));
  return (
    <Dialog
      title="Rename device"
      icon="phone"
      onClose={props.onClose}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={props.onClose} />
          <Button
            label="Save name"
            busy={ui.busy === "rename"}
            disabled={nameProblem(dialog.name) !== null}
            onPress={props.onConfirm}
          />
        </>
      }
    >
      <TextField
        label="Device name"
        value={dialog.name}
        onChange={props.onEditName}
        hint={`1 to ${NAME_MAX} characters. This is how the device is listed here and in the audit log.`}
        error={problem}
      />
    </Dialog>
  );
}

/** A row opened: what the device is, what its scope lets it do, and Revoke (at the main's own console). */
function Detail(props: DevicesViewProps & { device: RemoteDevice }) {
  const { device, state } = props;
  const now = useNow();
  const remote = state.data ? readOnly(state.data) : false;
  const scope = scopeOf(device);
  const words = SCOPE_WORDS[scope];
  const days = idleExpiresIn(device, now);
  const platform = PLATFORM_WORDS[device.platform];
  return (
    <Dialog
      title={device.name}
      icon={platform.icon}
      onClose={props.onClose}
      actions={
        <>
          <Button variant="secondary" label="Close" onPress={props.onClose} />
          {device.revoked || remote ? null : <Button variant="danger" label="Revoke" onPress={() => props.onAskRevoke(device.id)} />}
        </>
      }
    >
      <Stack gap={3}>
        <KeyValue
          columns="line"
          items={[
            { label: "Kind", value: platform.label },
            {
              label: "Scope",
              value: (
                <Stack direction="row" gap={2} align="center" wrap>
                  <Badge label={scope} tone="info" icon="shield" quiet />
                  <Text>{words.summary}</Text>
                </Stack>
              ),
            },
            ...(device.label ? [{ label: "Label", value: device.label }] : []),
            { label: "Paired", value: formatDate(device.created) },
            { label: "Last seen", value: formatAgo(device.last_seen, now) },
            { label: "Last address", value: device.last_ip, mono: true },
            device.revoked
              ? { label: "Revoked", value: device.revoked_at ? formatAgo(device.revoked_at, now) : "yes" }
              : { label: "Idle limit", value: days === null ? "-" : `revoked in ${plural(days, "day")} if it stays idle` },
            ...(device.revoked && device.refused_at ? [{ label: "Refused", value: `${formatAgo(device.refused_at, now)}, when it dialed in with its old token` }] : []),
          ]}
        />
        {device.revoked && device.refused_at ? (
          <Notice tone="warning" icon="lock" title={`${device.name} dialed in ${formatAgo(device.refused_at, now)} and was refused`}>
            {`It was told: ${refusedLine(device)} Nothing it sends is taken.`}
          </Notice>
        ) : null}
        <Grid min={220} gap={3}>
          <AllowList label="May" items={words.may} />
          <AllowList label="Never" items={words.never} refused />
        </Grid>
        {remote && !device.revoked ? (
          <Text size="sm" tone="muted">
            {`Revoke: ${ONLY_AT_MAIN}`}
          </Text>
        ) : null}
      </Stack>
    </Dialog>
  );
}
