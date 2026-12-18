import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { DevicesData, PairKind, } from "../../design/contract/devices";
import {
  Badge,
  Button,
  Card,
  ChoiceGroups,
  Code,
  CodeDisplay,
  EmptyState,
  Grid,
  KeyValue,
  Notice,
  ProgressBar,
  Screen,
  Skeleton,
  Spinner,
  Stack,
  Text,
} from "../../design/primitives";
import { groupedFingerprint } from "../workers/addWorker";
import { AllowList, Fingerprint } from "../workers/parts";
import { Question } from "./DeviceDialogs";
import { DeviceTable } from "./DeviceTable";
import { useNow } from "../shared/clock";
import { formatCountdown, plural } from "../shared/format";
import {
  IDLE_LIMIT_DAYS,
  KIND_WORDS,
  LAST_SECONDS,
  ONLY_AT_MAIN,
  PAIR_KINDS,
  POLL_MS,
  SCOPE_WORDS,
  activeDevices,
  codeExpired,
  codePhase,
  counts,
  lockLeft,
  readOnly,
  revokedDevices,
  secondsLeft,
  type DevicesUi,
  kindOfPlatform,
} from "./devices";
import { NOT_ENCRYPTED, NOT_ENCRYPTED_ADVICE, networkBadge } from "./network";

// S-29: Devices (Spec 30 section 12.7, PC only): the remote server, a short link and a typed code to
// pair a phone, and the list of paired devices with Revoke on each active row. A pure view of the
// screen's data and of what is open; the container reads the commands and runs the controls.
export interface DevicesViewProps {
  state: ScreenState<DevicesData>;
  ui: DevicesUi;
  /** Pair a new device: open the choice of the kind. */
  onPair: () => void;
  /** Make a code for the kind chosen, and New code: make another for the kind shown. */
  onMakeCode: () => void;
  onKind: (kind: PairKind) => void;
  /** Put the choice of the kind away. */
  onCancelPair: () => void;
  /** Open a row: what the device is and what it may do. */
  onAskDetail: (id: string) => void;
  onCopyLink: () => void;
  onAskRevoke: (id: string) => void;
  /** Left out while no command renames a device: no Rename in the row's menu. */
  onAskRename?: ((id: string) => void) | undefined;
  onEditName: (name: string) => void;
  /** The question that is open is answered Yes. */
  onConfirm: () => void;
  onClose: () => void;
  onRetry: () => void;
  /** Drawn first: the desktop app's own pairing with a main (DIST-07). */
  top?: ReactNode;
}

export function DevicesView(props: DevicesViewProps) {
  const { state, ui } = props;
  const data = state.data;
  const total = data ? counts(data) : null;
  const subtitle = !data
    ? undefined
    : data.server.running
      ? `${plural(total?.active ?? 0, "active device")}, ${plural(total?.revoked ?? 0, "revoked device")}`
      : "Remote mode is off";
  const remote = data ? readOnly(data) : false;
  const canPair = Boolean(data?.server.running) && !remote;
  const showAside = canPair && !ui.choosing && !data?.code && !data?.just_paired && (data?.devices.length ?? 0) > 0;
  return (
    <Screen
      title="Devices"
      subtitle={subtitle}
      aside={showAside ? <Button icon="plus" label="Pair a new device" onPress={props.onPair} /> : null}
    >
      <Stack gap={4}>
        {props.top}
        {remote && data ? <RemoteNotice data={data} /> : null}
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

function RemoteNotice({ data }: { data: DevicesData }) {
  const who = data.viewed?.remote_name ?? "a remote";
  const main = data.server.name ?? "the main";
  return (
    <Notice tone="info" icon="lock" title={ONLY_AT_MAIN}>
      {`Seen from ${who}: this list is read only. Pairing, renaming and revoking devices is done in the main's web UI on ${main} itself, never from a remote.`}
    </Notice>
  );
}

function Loaded(props: DevicesViewProps & { data: DevicesData }) {
  const { data, ui } = props;
  const now = useNow();
  const codeShown = data.code !== null;
  const remote = readOnly(data);
  const active = activeDevices(data);
  const revoked = revokedDevices(data);
  const justPaired = data.just_paired ? data.devices.find((device) => device.id === data.just_paired?.id) : undefined;
  const pairedKind = justPaired ? KIND_WORDS[kindOfPlatform(justPaired.platform)] : KIND_WORDS.phone;
  return (
    <Stack gap={4}>
      <ServerCard data={data} codeShown={codeShown} />
      {data.server.running && !remote && ui.choosing ? <KindCard {...props} data={data} now={now} /> : null}
      {data.server.running && !remote && data.code && !ui.choosing ? <PairCard {...props} code={data.code} now={now} /> : null}
      {data.just_paired ? (
        <Notice
          tone="success"
          title={`Paired: ${data.just_paired.name} from ${data.just_paired.last_ip}`}
          action={{ label: "Revoke", onPress: () => props.onAskRevoke(data.just_paired?.id ?? ""), variant: "danger" }}
          secondaryAction={{ label: "Pair another device", onPress: props.onPair }}
        >
          {pairedKind.scope === "mobile"
            ? "It can use the app now. If this was not you, revoke it here: it stops working at once."
            : `The code is used. The ${pairedKind.noun} works as a remote of ${data.server.name ?? "this main"} now, with the scope operator. If this was not you, revoke it here: it stops working at once.`}
        </Notice>
      ) : null}
      {data.devices.length === 0 ? (
        data.server.running && !codeShown && !data.just_paired && !ui.choosing ? (
          <EmptyState
            icon="phone"
            title="No devices paired"
            action={remote ? undefined : { label: "Pair a new device", onPress: props.onPair }}
          >
            <Text tone="muted">
              {remote
                ? `${ONLY_AT_MAIN} No laptop, phone or desktop app is paired with ${data.server.name ?? "the main"} yet.`
                : "Pair a laptop to run research from it, a phone to watch runs and paper trading, or the desktop app on another PC. This main shows a code; the new device types it."}
            </Text>
          </EmptyState>
        ) : null
      ) : (
        <>
          {active.length > 0 ? (
            <Card title="Paired devices">
              <DeviceTable {...props} label="Paired devices" rows={active} now={now} fresh={ui.fresh} remote={remote} />
              <Text size="sm" tone="muted">
                {`A device that is not used for ${IDLE_LIMIT_DAYS} days is revoked on its next request.`}
              </Text>
            </Card>
          ) : null}
          {revoked.length > 0 ? (
            <Card title="Revoked">
              <DeviceTable {...props} label="Revoked devices" rows={revoked} now={now} fresh={[]} remote={remote} />
              <Text size="sm" tone="muted">
                A revoked device keeps nothing: to use it again, pair it with a new code.
              </Text>
            </Card>
          ) : null}
        </>
      )}
    </Stack>
  );
}

/** Pair a new device, first step: which kind. The kind picks the scope the code grants. */
function KindCard(props: DevicesViewProps & { data: DevicesData; now: Date }) {
  const { ui, now } = props;
  const chosen = KIND_WORDS[ui.kind];
  const scope = SCOPE_WORDS[chosen.scope];
  const locked = lockLeft(ui.locked_until, now);
  return (
    <Card title="Pair a new device" tone="raised">
      <Stack gap={4}>
        <ChoiceGroups
          label="What will you pair?"
          value={ui.kind}
          onChange={(value) => {
            const kind = PAIR_KINDS.find((candidate) => candidate === value);
            if (kind) {
              props.onKind(kind);
            }
          }}
          groups={[
            {
              label: "Kind of device",
              hint: "The kind decides what the device may do. It cannot be widened later.",
              options: PAIR_KINDS.map((kind) => ({
                value: kind,
                label: `${KIND_WORDS[kind].label}, scope ${KIND_WORDS[kind].scope}`,
                detail: KIND_WORDS[kind].how,
              })),
            },
          ]}
        />
        <ScopeLists scope={chosen.scope} name={`A ${chosen.noun}`} summary={scope.summary} />
        {locked > 0 ? <LockNotice seconds={locked} /> : null}
        <Stack direction="row" gap={2} wrap>
          <Button label="Make a code" icon="key" busy={ui.busy === "code"} disabled={locked > 0} onPress={props.onMakeCode} />
          <Button variant="secondary" label="Cancel" onPress={props.onCancelPair} />
        </Stack>
      </Stack>
    </Card>
  );
}

function ScopeLists({ scope, name, summary }: { scope: keyof typeof SCOPE_WORDS; name: string; summary: string }) {
  const words = SCOPE_WORDS[scope];
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={2} align="center" wrap>
        <Text weight="medium">Scope it gets</Text>
        <Badge label={scope} tone="info" icon="shield" />
        <Text tone="muted" size="sm">
          {summary}
        </Text>
      </Stack>
      <Grid min={240} gap={3}>
        <AllowList label={`${name} may`} items={words.may} />
        <AllowList label="Never" items={words.never} refused />
      </Grid>
    </Stack>
  );
}

function LockNotice({ seconds }: { seconds: number }) {
  return (
    <Notice tone="warning" icon="clock" title={`Too many tries: wait ${seconds} s`}>
      Wrong codes were typed on a device, or codes were made too often. The main takes no new code until the wait is over;
      then make a new code.
    </Notice>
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

/** How the device of each kind uses the code: the link a phone opens, the page a laptop opens in its browser, the
 * address the desktop app is given. */
function howWords(kind: PairKind, main: string): { intro: string; linkLabel: string } {
  if (kind === "laptop") {
    return {
      intro: `On the laptop, open this address in its browser. ${main} shows its pairing page there: compare the fingerprint, then type the code.`,
      linkLabel: "Address to open on the laptop",
    };
  }
  if (kind === "desktop") {
    return {
      intro: `In the desktop app on the other PC, choose Pair with a main, type this address, compare the fingerprint, then type the code.`,
      linkLabel: "Address to type in the desktop app",
    };
  }
  return {
    intro: "On the phone, open the link, or open the app and tap Pair with a PC and type the address. Then type the code.",
    linkLabel: "Link",
  };
}

function PairCard(props: DevicesViewProps & { data: DevicesData; code: PairCode; now: Date }) {
  const { data, code, now, ui } = props;
  const left = secondsLeft(code, now);
  const expired = codeExpired(code, now);
  const phase = codePhase(code, now);
  const network = data.server.network ? networkBadge(data.server.network) : null;
  const kind = KIND_WORDS[code.kind];
  const main = data.server.name ?? "this main";
  const how = howWords(code.kind, main);
  const locked = lockLeft(ui.locked_until, now);
  return (
    <Card title={`Pair a ${kind.noun}`} tone="raised">
      <Stack gap={4}>
        <Text>{how.intro}</Text>
        <Grid min={280} gap={4}>
          <Stack gap={2}>
            <Text size="sm" tone="muted">
              {how.linkLabel}
            </Text>
            <Text variant="mono" weight="medium">
              {code.link}
            </Text>
            <Stack direction="row" gap={2} wrap align="center">
              <Button
                variant="secondary"
                icon={ui.copied ? "check" : "copy"}
                label={ui.copied ? (code.kind === "desktop" ? "Address copied" : "Link copied") : code.kind === "desktop" ? "Copy the address" : "Copy link"}
                onPress={props.onCopyLink}
              />
              {expired || locked > 0 ? null : (
                <Button variant="secondary" icon="refresh" label="New code" busy={ui.busy === "code"} onPress={props.onMakeCode} />
              )}
              <Button variant="ghost" label="Change kind" onPress={props.onPair} />
            </Stack>
            {ui.copied ? (
              <Text announce size="sm" tone="success">
                {code.kind === "desktop"
                  ? "The address is on the clipboard. The code is never copied: read it out or type it."
                  : "The link is on the clipboard. The code is never copied: read it out or type it."}
              </Text>
            ) : null}
            {network?.open ? <NotEncrypted /> : null}
          </Stack>
          {locked > 0 ? (
            <LockNotice seconds={locked} />
          ) : expired ? (
            <Notice
              tone="warning"
              title="This code expired"
              action={{ label: "Make a new code", onPress: props.onMakeCode, variant: "primary" }}
            >
              {`A code works once and for ${Math.round(code.ttl_seconds / 60)} minutes. The ${code.kind === "phone" ? "link" : "address"} stays the same; make a new code and type that one.`}
            </Notice>
          ) : (
            <Stack gap={2}>
              <CodeDisplay label={`Code, typed on the ${kind.noun}`} value={code.code} />
              <ProgressBar
                label="Time left for this code"
                value={Math.min(1, left / Math.max(1, code.ttl_seconds))}
                tone={phase === "last-minute" ? "warning" : "accent"}
              />
              <Stack direction="row" gap={2} align="center" wrap>
                <Text size="sm" tone={left <= LAST_SECONDS ? "warning" : "muted"} variant="number">
                  {`Expires in ${formatCountdown(left)}`}
                </Text>
                {phase === "last-minute" ? <Badge label="Less than a minute left" tone="warning" icon="clock" /> : null}
              </Stack>
              {code.replaced > 0 ? (
                <Text size="sm" tone="muted">
                  The earlier code no longer works.
                </Text>
              ) : null}
            </Stack>
          )}
        </Grid>
        <Grid min={280} gap={4}>
          <Stack gap={2}>
            {data.server.fp ? (
              <>
                <Fingerprint label={`Fingerprint of ${main}'s certificate`} value={groupedFingerprint(data.server.fp)} />
                <Text size="sm" tone="muted">
                  {`Compare this on the new device: its pairing screen shows the fingerprint it reached. Pair only if every group is the same.`}
                </Text>
              </>
            ) : (
              <Text size="sm" tone="muted">
                No certificate fingerprint to compare: this address is plain HTTP. Use a VPN address.
              </Text>
            )}
          </Stack>
          <ScopeLists scope={kind.scope} name={`This ${kind.noun}`} summary={SCOPE_WORDS[kind.scope].summary} />
        </Grid>
        {expired || locked > 0 ? null : (
          <Stack direction="row" gap={2} align="center">
            <Spinner label={`Waiting for the ${kind.noun}`} />
            <Text size="sm" tone="muted">
              {`Waiting for the ${kind.noun}. The list below refreshes every ${POLL_MS / 1000} s.`}
            </Text>
          </Stack>
        )}
      </Stack>
    </Card>
  );
}
