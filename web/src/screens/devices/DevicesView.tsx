import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { DevicesData, RemoteDevice } from "../../design/contract/devices";
import {
  Badge,
  Button,
  Card,
  Code,
  CodeDisplay,
  Dialog,
  EmptyState,
  Grid,
  KeyValue,
  Notice,
  ProgressBar,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Table,
  Text,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, formatCountdown, formatDate, plural } from "../shared/format";
import {
  POLL_MS,
  codeExpired,
  counts,
  idleDays,
  idleDaysLeft,
  secondsLeft,
  type DevicesUi,
} from "./devices";
import { NOT_ENCRYPTED, NOT_ENCRYPTED_ADVICE, networkBadge } from "./network";

// S-29: Devices (Spec 30 section 12.7, PC only): the remote server, a short link and a typed code to
// pair a phone, and the list of paired devices with Revoke on each active row. A pure view of the
// screen's data and of what is open; the container reads the commands and runs the controls.

export interface DevicesViewProps {
  state: ScreenState<DevicesData>;
  ui: DevicesUi;
  /** Pair a phone, and New code: make a code. */
  onPair: () => void;
  onCopyLink: () => void;
  onAskRevoke: (id: string) => void;
  /** The question that is open is answered Yes. */
  onConfirm: () => void;
  onClose: () => void;
  onRetry: () => void;
  /** Pair a laptop (DIST-03), drawn under the server card while the server runs. */
  laptop?: ReactNode;
}

const PLATFORM: Record<string, string> = { ios: "iOS", android: "Android", laptop: "Laptop", desktop: "Desktop app", worker: "Worker" };
/** The last minute of a code is drawn as a warning. */
const LAST_SECONDS = 60;

export function DevicesView(props: DevicesViewProps) {
  const { state, ui } = props;
  const data = state.data;
  const total = data ? counts(data) : null;
  const subtitle = !data
    ? undefined
    : data.server.running
      ? `${plural(total?.active ?? 0, "active device")}, ${plural(total?.revoked ?? 0, "revoked device")}`
      : "Remote mode is off";
  const canPair = Boolean(data?.server.running);
  const showAside = canPair && !data?.code && !data?.just_paired && (data?.devices.length ?? 0) > 0;
  return (
    <Screen
      title="Devices"
      subtitle={subtitle}
      aside={
        showAside ? (
          <Button icon="phone" label="Pair a phone" busy={ui.busy === "code"} onPress={props.onPair} />
        ) : null
      }
    >
      <Stack gap={4}>
        {state.stale && state.error && data ? (
          <Notice
            tone="warning"
            title="The list could not be refreshed"
            action={{ label: "Retry", onPress: props.onRetry }}
          >
            {`${state.error.message} The devices below are the last ones read.`}
          </Notice>
        ) : null}
        {ui.problem ? (
          <Notice tone="danger" title="That did not work">
            {ui.problem}
          </Notice>
        ) : null}
        <Body {...props} />
      </Stack>
      <Question {...props} />
    </Screen>
  );
}

function Body(props: DevicesViewProps) {
  const { state } = props;
  const data = state.data;
  if (state.status === "loading") {
    return (
      <Stack gap={4}>
        <Skeleton label="Loading the server" shape="detail" rows={3} />
        <Skeleton label="Loading the devices" shape="table" rows={4} slow={state.slow} />
      </Stack>
    );
  }
  if (!data) {
    return (
      <Notice
        tone="danger"
        title="The devices did not load"
        action={{ label: "Retry", onPress: props.onRetry, variant: "secondary" }}
      >
        {state.error?.message ?? "The server did not answer."}
      </Notice>
    );
  }
  return <Loaded {...props} data={data} />;
}

function Loaded(props: DevicesViewProps & { data: DevicesData }) {
  const { data, ui } = props;
  const now = useNow();
  const codeShown = data.code !== null;
  return (
    <Stack gap={4}>
      <ServerCard data={data} codeShown={codeShown} />
      {data.server.running ? props.laptop : null}
      {data.server.running && data.code ? <PairCard {...props} code={data.code} now={now} /> : null}
      {data.just_paired ? (
        <Notice
          tone="success"
          title={`Paired: ${data.just_paired.name} from ${data.just_paired.last_ip}`}
          action={{ label: "Revoke", onPress: () => props.onAskRevoke(data.just_paired?.id ?? ""), variant: "danger" }}
          secondaryAction={{ label: "Pair another phone", onPress: props.onPair }}
        >
          It can use the app now. If this was not you, revoke it here: it stops working at once.
        </Notice>
      ) : null}
      {data.devices.length === 0 ? (
        data.server.running && !codeShown && !data.just_paired ? (
          <EmptyState
            icon="phone"
            title="No paired devices"
            action={{ label: "Pair a phone", onPress: props.onPair }}
          >
            <Text tone="muted">
              Pair a phone to watch runs and paper trading away from this PC. The PC shows a short link and a
              code; you open the link on the phone and type the code.
            </Text>
          </EmptyState>
        ) : null
      ) : (
        <Card
          title="Paired devices"
          actions={<Text tone="muted" size="sm">{plural(data.devices.length, "device")}</Text>}
        >
          <DeviceTable {...props} now={now} fresh={ui.fresh} />
          <Text size="sm" tone="muted">
            A device that is not used for 90 days is revoked on its next request.
          </Text>
        </Card>
      )}
    </Stack>
  );
}

function ServerCard({ data, codeShown }: { data: DevicesData; codeShown: boolean }) {
  const { server } = data;
  if (!server.running || !server.network) {
    return (
      <Card title="Remote server" actions={<Badge label="Off" tone="muted" dot />}>
        <Stack gap={3}>
          <Text>
            Remote mode is off. It is off by default, so no phone can reach this PC and none can pair.
          </Text>
          <Text weight="medium">Start it in a terminal:</Text>
          <Code label="Command that starts remote mode">vth serve --remote --host auto</Code>
          <Text tone="muted" size="sm">
            --host auto picks the VPN address of this PC when there is one. Then open this page again and press
            Pair a phone.
          </Text>
        </Stack>
      </Card>
    );
  }
  const badge = networkBadge(server.network);
  return (
    <Card title="Remote server" actions={<Badge label="Running" tone="success" dot />}>
      <Stack gap={3}>
        <KeyValue
          items={[
            { label: "Name", value: server.name ?? "-" },
            { label: "Address", value: server.url ?? "-", mono: true },
            {
              label: "Network",
              value: (
                <Stack gap={1} align="start">
                  <Badge label={badge.label} tone={badge.tone} icon={badge.icon} />
                  <Text size="sm" tone="muted">
                    {badge.detail}
                  </Text>
                </Stack>
              ),
            },
            ...(server.fp ? [{ label: "Certificate fingerprint", value: server.fp, mono: true }] : []),
          ]}
        />
        {badge.open && !codeShown ? <NotEncrypted /> : null}
      </Stack>
    </Card>
  );
}

function NotEncrypted() {
  return (
    <Notice tone="danger" title={NOT_ENCRYPTED}>
      {NOT_ENCRYPTED_ADVICE}
    </Notice>
  );
}

type PairCode = NonNullable<DevicesData["code"]>;

function PairCard(props: DevicesViewProps & { data: DevicesData; code: PairCode; now: Date }) {
  const { data, code, now, ui } = props;
  const left = secondsLeft(code, now);
  const expired = codeExpired(code, now);
  const network = data.server.network ? networkBadge(data.server.network) : null;
  return (
    <Card title="Pair a phone" tone="raised">
      <Stack gap={4}>
        <Text>
          On the phone, open the link, or open the app and tap Pair with a PC and type the address. Then type
          the code.
        </Text>
        <Grid min={280} gap={4}>
          <Stack gap={2}>
            <Text size="sm" tone="muted">
              Link
            </Text>
            <Text variant="mono" weight="medium">
              {code.link}
            </Text>
            <Stack direction="row" gap={2} wrap align="center">
              <Button
                variant="secondary"
                icon={ui.copied ? "check" : "copy"}
                label={ui.copied ? "Link copied" : "Copy link"}
                onPress={props.onCopyLink}
              />
              {expired ? null : (
                <Button variant="secondary" icon="refresh" label="New code" busy={ui.busy === "code"} onPress={props.onPair} />
              )}
            </Stack>
            {ui.copied ? (
              <Text announce size="sm" tone="success">
                The link is on the clipboard. The code is never copied: read it out or type it.
              </Text>
            ) : null}
            {network?.open ? <NotEncrypted /> : null}
          </Stack>
          {expired ? (
            <Notice
              tone="warning"
              title="This code expired"
              action={{ label: "New code", onPress: props.onPair, variant: "primary" }}
            >
              A code works once and for 5 minutes. The link stays the same; make a new code and type that one.
            </Notice>
          ) : (
            <Stack gap={2}>
              <CodeDisplay label="Code, typed on the phone" value={code.code} />
              <ProgressBar
                label="Time left for this code"
                value={Math.min(1, left / Math.max(1, code.ttl_seconds))}
                tone={left <= LAST_SECONDS ? "warning" : "accent"}
              />
              <Text size="sm" tone={left <= LAST_SECONDS ? "warning" : "muted"} variant="number">
                {`Expires in ${formatCountdown(left)}`}
              </Text>
              {code.replaced > 0 ? (
                <Text size="sm" tone="muted">
                  The earlier code no longer works.
                </Text>
              ) : null}
            </Stack>
          )}
        </Grid>
        {expired ? null : (
          <Stack direction="row" gap={2} align="center">
            <Spinner label="Waiting for the phone" />
            <Text size="sm" tone="muted">
              {`Waiting for the phone. The list below refreshes every ${POLL_MS / 1000} s.`}
            </Text>
          </Stack>
        )}
      </Stack>
    </Card>
  );
}

function DeviceTable(props: DevicesViewProps & { data: DevicesData; now: Date; fresh: readonly string[] }) {
  const { data, now, fresh } = props;
  return (
    <Table
      label="Paired devices"
      dense
      rows={data.devices}
      rowKey={(device) => device.id}
      highlight={(device) => fresh.includes(device.id)}
      muted={(device) => device.revoked}
      columns={[
        {
          key: "name",
          header: "Device",
          primary: true,
          cell: (device) => (
            <Stack gap={0}>
              <Text weight="medium" lines={2}>
                {device.name}
              </Text>
              {device.label ? (
                <Text size="sm" tone="muted" lines={1}>
                  {device.label}
                </Text>
              ) : null}
            </Stack>
          ),
        },
        {
          key: "platform",
          header: "Platform",
          optional: true,
          cell: (device) => <Text size="sm">{PLATFORM[device.platform] ?? device.platform}</Text>,
        },
        {
          key: "seen",
          header: "Last seen",
          cell: (device) => (
            <Text size="sm" tone={device.revoked ? "muted" : "default"} nowrap>
              {formatAgo(device.last_seen, now)}
            </Text>
          ),
        },
        {
          key: "ip",
          header: "Last address",
          optional: true,
          cell: (device) => (
            <Text variant="mono" tone="muted" nowrap>
              {device.last_ip}
            </Text>
          ),
        },
        {
          key: "created",
          header: "Paired",
          optional: true,
          cell: (device) => (
            <Text size="sm" tone="muted" variant="number">
              {formatDate(device.created)}
            </Text>
          ),
        },
        {
          key: "state",
          header: "State",
          cell: (device) => <DeviceState device={device} now={now} fresh={fresh.includes(device.id)} />,
        },
        {
          key: "actions",
          header: "Actions",
          align: "end",
          cell: (device) =>
            device.revoked ? null : (
              <Stack direction="row" gap={1}>
                <Button
                  size="sm"
                  variant="secondary"
                  label="Revoke"
                  context={device.name}
                  onPress={() => props.onAskRevoke(device.id)}
                />
              </Stack>
            ),
        },
      ]}
    />
  );
}

function DeviceState({ device, now, fresh }: { device: RemoteDevice; now: Date; fresh: boolean }) {
  if (device.revoked) {
    return (
      <Stack gap={1} align="start">
        <Badge label="Revoked" tone="muted" icon="close" />
        <Text size="sm" tone="muted" nowrap>
          {device.revoked_at ? formatAgo(device.revoked_at, now) : ""}
        </Text>
      </Stack>
    );
  }
  const left = idleDaysLeft(device, now);
  return (
    <Stack gap={1} align="start">
      {left === null ? (
        <Badge label="Active" tone="success" dot />
      ) : (
        <Badge label={`Idle ${plural(idleDays(device, now), "day")}`} tone="warning" icon="clock" />
      )}
      {left === null ? null : (
        <Text size="sm" tone="warning" nowrap>
          {left === 0 ? "Revoked on its next request" : `Revoked in ${plural(left, "day")}`}
        </Text>
      )}
      {fresh ? <Badge label="Just paired" tone="info" icon="sparkles" /> : null}
    </Stack>
  );
}

/** The question that is open: revoke a device. */
function Question(props: DevicesViewProps) {
  const { state, ui } = props;
  const dialog = ui.dialog;
  if (!dialog || !state.data) {
    return null;
  }
  const device = state.data.devices.find((candidate) => candidate.id === dialog.id);
  const name = device?.name ?? "this device";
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
        <Text tone="muted">To use the phone again, pair it with a new code.</Text>
      </Stack>
    </Dialog>
  );
}
