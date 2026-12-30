import type { ScreenState } from "../../design/contract/common";
import { shownParts } from "../../design/contract/pluginIds";
import type { Job, MainLink, MainNode, PlacedSchedule, ReadyDataset, ReadyPlugin, Worker, WorkerReady } from "../../design/contract/workers";
import { Badge, Button, Card, CopyCode, DenseTable, EmptyState, KeyValue, Meter, Notice, OwnerBadge, PluginId, Screen, Skeleton, Stack, StatusChip, Text, type DenseColumn } from "../../design/primitives";
import { JobStateChip, WorkerStateChip } from "./parts";
import { formatBytes } from "../datasets/format";
import { useNow } from "../shared/clock";
import { formatAgo, formatDateTime, plural } from "../shared/format";
import { ACCEPT_COMMANDS } from "../schedules/node";
import type { WorkerAsk } from "./ask";
import { DATASET_MATCH, PLUGIN_MATCH, acceptsText, attemptText, datasetNote, installsOf, jobDuration, readyCounts, shortHash, type WorkerDetailData } from "./detail";
import { PlacedSchedules } from "./PlacedSchedules";
import { WorkerAskDialog } from "./WorkerAskDialog";
import {
  MAIN_IS,
  ONLY_AT_MAIN,
  SPOOL_FULL,
  UNVERIFIABLE,
  UPDATE_COMMAND,
  canManage,
  canRevoke,
  factsAsOf,
  lastVerifiedText,
  loadWord,
  protocolWords,
  reconnectText,
  skewText,
  skewWhy,
  spoolFull,
  versionWords,
} from "./workers";

// The page of one worker (UX-10, PC): its state and the reason, what the main knows of it, what it has ready (datasets
// with their content hash, plugins with their versions, compared with the main) and its jobs. Offline, its readiness is
// what it was at the last check, greyed and dated; its facts and spool too, as of the last good report. Revoked, the page
// reads only. A remote sees it all with no Rename and no Revoke. A pure view.

export interface WorkerDetailViewProps {
  state: ScreenState<WorkerDetailData>;
  ask: WorkerAsk;
  askBusy?: boolean | undefined;
  /** The gallery draws Check now on its way. */
  checking?: boolean | undefined;
  /** The command copied just now. */
  copied: string | null;
  onCopy: (text: string) => void;
  onCheck: () => unknown;
  onRename: () => void;
  onRevoke: () => void;
  onAskName: (text: string) => void;
  onAskTyped: (text: string) => void;
  onAskConfirm: () => unknown;
  onAskClose: () => void;
  onOpenJob: (id: string) => void;
  onOpenSchedule: (bot: string, id: string) => void;
  onAdd: () => void;
  onWorkers: () => void;
  onRetry: () => void;
  /** The page's link to its main; left out, it answers. While it does not, the shell's banner says so and the page draws no error of its own. */
  link?: MainLink | undefined;
}

export function WorkerDetailView(props: WorkerDetailViewProps) {
  const { state } = props;
  const back = { label: "Workers", onPress: props.onWorkers };
  const data = state.data;
  if (state.status === "loading" || (!data && state.status !== "error")) {
    return (
      <Screen title="Worker" subtitle="Reading the worker" back={back}>
        <Stack gap={3}>
          <Skeleton label="Loading the worker" shape="detail" slow={state.slow} />
          <Skeleton label="Loading its readiness" shape="table" rows={6} slow={state.slow} />
        </Stack>
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen title="Worker" back={back}>
        {props.link && props.link.state !== "connected" ? null : (
          <Notice tone="danger" title="The worker did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error?.message ?? "The main did not answer."}
          </Notice>
        )}
      </Screen>
    );
  }
  if (!data.worker) {
    return <MainPage {...props} main={data.list.main} jobs={data.jobs} schedules={data.schedules} remote={data.list.viewed_from.from === "remote"} />;
  }
  return <WorkerPage {...props} data={data} worker={data.worker} />;
}

function WorkerPage(props: WorkerDetailViewProps & { data: WorkerDetailData; worker: Worker }) {
  const { data, worker } = props;
  const now = useNow();
  const viewed = data.list.viewed_from;
  const manage = canRevoke(worker, viewed);
  const revoked = worker.state === "revoked";
  const spool = worker.spool ?? data.ready?.spool ?? null;
  const skew = skewText(worker, data.list.main.name);
  const accepts = acceptsText(worker, data.ready);
  const aside = revoked ? (
    canManage(viewed) ? <Button variant="secondary" label="Add worker" icon="plus" onPress={props.onAdd} /> : null
  ) : (
    <Stack direction="row" gap={2}>
      {manage ? <Button variant="secondary" label="Rename" icon="edit" onPress={props.onRename} popup="dialog" mainOnly /> : null}
      <Button variant="secondary" label="Check now" icon="refresh" kind="read" needsMain busy={props.checking} onPress={props.onCheck} />
      {manage ? <Button variant="danger" label="Revoke" icon="close" onPress={props.onRevoke} popup="dialog" mainOnly /> : null}
    </Stack>
  );
  return (
    <Screen title={worker.name} subtitle={`Worker at ${worker.url}, paired ${formatAgo(worker.paired_at, now)}`} back={{ label: "Workers", onPress: props.onWorkers }} aside={aside}>
      <Stack gap={3}>
        {props.link && props.link.state !== "connected" ? null : props.state.stale && props.state.error ? (
          <Notice tone="warning" title="The worker could not be read again" action={{ label: "Try again", onPress: props.onRetry }}>
            {`${props.state.error.message} Showing what was read ${formatAgo(props.state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        <Stack direction="row" gap={2} align="center" wrap>
          <WorkerStateChip state={worker.state} />
          {reconnectText(worker) ? <Badge label={reconnectText(worker) ?? ""} tone="info" icon="refresh" quiet /> : null}
          <Text>{worker.reason}</Text>
          <Text tone="muted" size="sm">{`Last verified ${lastVerifiedText(worker.last_verified, now)}`}</Text>
        </Stack>
        {revoked ? (
          <Notice tone="info" icon="lock" title={`Revoked on ${formatDateTime(worker.revoked_at)} by ${worker.revoked_by ?? "the main's console"}`} action={canManage(viewed) ? { label: "Add worker", onPress: props.onAdd } : undefined}>
            The main no longer dials it and keeps no token for it. What it ran stays on the main. To use this computer again, pair it again with a new code.
          </Notice>
        ) : null}
        {skew && worker.skew ? (
          <Notice tone="danger" title={skew}>
            <Stack gap={2}>
              <Text>{skewWhy(worker, data.list.main)}</Text>
              <Text weight="medium">{worker.skew.side === "worker" ? `Next: at ${worker.name}'s own console` : `Next: at ${data.list.main.name}'s own console, the main`}</Text>
              <CopyCode label="Update command" value={UPDATE_COMMAND} copied={props.copied === UPDATE_COMMAND} onCopy={() => props.onCopy(UPDATE_COMMAND)} />
              <Text tone="muted" size="sm">Then Check now: the main reads its version again.</Text>
            </Stack>
          </Notice>
        ) : null}
        {(worker.unverifiable_jobs ?? 0) > 0 ? (
          <Notice tone="warning" icon="wifiOff" title={`${worker.name} did not answer ${worker.missed && worker.missed > 1 ? `${worker.missed} times` : "once"}. ${plural(worker.unverifiable_jobs ?? 0, "job")} may still be running there.`}>
            Its running jobs are unverifiable: the main cannot tell whether they run or stopped. Each is marked lost once the heartbeat window ends and a stop check fails; then it can be retried here or on another worker.
          </Notice>
        ) : null}
        {(worker.unconfirmed_stops ?? 0) > 0 ? (
          <Notice tone="warning" title={worker.unconfirmed_stops === 1 ? "1 stop sent, not confirmed" : `${worker.unconfirmed_stops} stops sent, not confirmed`}>
            {`${worker.name} did not confirm a cancel. The job may still run there. Open the job to check again or to mark it lost.`}
          </Notice>
        ) : null}
        {spool && !revoked ? <Spool name={worker.name} spool={spool} asOf={worker.spool ? factsAsOf(worker, now) : null} /> : null}
        {!manage && !revoked && viewed.from === "remote" ? (
          <Text tone="muted" size="sm">
            {`Rename and Revoke: ${ONLY_AT_MAIN}`}
          </Text>
        ) : null}
        <Card title="Facts">
          <KeyValue
            items={[
              { label: "Address", value: worker.url, mono: true },
              { label: "Node id", value: worker.id, mono: true },
              { label: "Version", value: versionWords(worker.facts.version, data.list.main.version) ?? (worker.state === "checking" ? "unchecked" : UNVERIFIABLE) },
              { label: "Protocol", value: worker.facts.protocol ? `speaks ${protocolWords(worker.facts.protocol)}` : worker.state === "checking" ? "unchecked" : UNVERIFIABLE },
              { label: "OS", value: worker.facts.os ?? (worker.state === "checking" ? "unchecked" : UNVERIFIABLE) },
              { label: "Load", value: loadWord(worker) },
              { label: "Paired", value: formatDateTime(worker.paired_at) },
              { label: "Last verified", value: worker.last_verified ? formatDateTime(worker.last_verified) : "never" },
              { label: "Scope", value: <Badge label="worker" tone="info" icon="server" /> },
              { label: "Accepts commands", value: accepts },
              { label: "Fingerprint", value: worker.fingerprint, mono: true },
            ]}
          />
          {accepts === "No" ? (
            <Stack gap={2}>
              <Text size="sm">{`${worker.name} does not run command schedules. To let it, type this at its own console:`}</Text>
              <CopyCode label={`Command for ${worker.name}'s console`} value={ACCEPT_COMMANDS} copied={props.copied === ACCEPT_COMMANDS} onCopy={() => props.onCopy(ACCEPT_COMMANDS)} />
            </Stack>
          ) : null}
          {!worker.facts_current && !revoked && worker.state !== "checking" && worker.state !== "incompatible" ? (
            <Text tone="muted" size="sm">
              {`These facts are ${factsAsOf(worker, now) ?? `as of ${lastVerifiedText(worker.last_verified, now)}`}, its last good check: unverifiable now.`}
            </Text>
          ) : null}
        </Card>
        <Readiness ready={data.ready} worker={worker} copied={props.copied} onCopy={props.onCopy} />
        {revoked ? null : <PlacedSchedules schedules={data.schedules} name={worker.name} worker={worker} onOpen={props.onOpenSchedule} />}
        <Jobs jobs={data.jobs} name={worker.name} onOpen={props.onOpenJob} />
      </Stack>
      <WorkerAskDialog
        ask={props.ask}
        worker={worker}
        taken={[data.list.main.name, ...data.list.workers.filter((one) => one.id !== worker.id && one.state !== "revoked").map((one) => one.name)]}
        running={data.jobs.filter((one) => one.state === "running").length}
        busy={props.askBusy}
        onName={props.onAskName}
        onTyped={props.onAskTyped}
        onConfirm={props.onAskConfirm}
        onClose={props.onAskClose}
      />
    </Screen>
  );
}

/** The result spool a worker reported: what waits, the meter against its cap, and full when it takes no new job. */
function Spool({ name, spool, asOf }: { name: string; spool: NonNullable<Worker["spool"]>; asOf: string | null }) {
  const full = spoolFull(spool);
  const size = `${formatBytes(spool.bytes)} of ${formatBytes(spool.cap_bytes)}`;
  return (
    <Card title="Result spool">
      <Stack gap={2}>
        {full ? (
          <Notice tone="warning" title={SPOOL_FULL}>
            {`${name} finished jobs while the main was away and its spool is full. It takes jobs again once the main has imported them and there is room.`}
          </Notice>
        ) : null}
        <Text weight="medium">{`${plural(spool.results, "result")} waiting (${size} spool)${asOf ? `, ${asOf}` : ""}`}</Text>
        <Meter label={`Spool of ${name}`} value={spool.bytes} max={spool.cap_bytes} text={size} />
        <Text tone="muted" size="sm">
          {`${name} keeps the results of jobs it finished while the main was away in a bounded spool. They are sent when the main reaches it again: the main checks each hash and imports them into its runs.`}
        </Text>
      </Stack>
    </Card>
  );
}

function Match({ label, tone, unverifiable }: { label: string; tone: "success" | "warning" | "danger" | "info" | "muted"; unverifiable: boolean }) {
  return <StatusChip label={label} tone={unverifiable ? "muted" : tone} />;
}

/** A package by its shown name and mark; one whose row carries no id or no tier by the name pip knows it by. */
function PluginCell({ row, muted }: { row: ReadyPlugin; muted: boolean }) {
  const tone = muted ? "muted" : undefined;
  if (!row.display || !row.tier) {
    return <Text variant="mono" tone={tone}>{row.id}</Text>;
  }
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text variant="mono" tone={tone}>
        <PluginId {...shownParts(row.display, row.tier)} />
      </Text>
      <OwnerBadge tier={row.tier} />
    </Stack>
  );
}

function Readiness({ ready, worker, copied, onCopy }: { ready: WorkerReady | null; worker: Worker; copied: string | null; onCopy: (text: string) => void }) {
  const now = useNow();
  if (!ready || worker.state === "checking") {
    return (
      <Card title="Readiness">
        <Text tone="muted">{`Unchecked: the main is reading what ${worker.name} has ready. Nothing is missing until it answers.`}</Text>
      </Card>
    );
  }
  const stale = !ready.current;
  const counts = readyCounts(ready);
  const installs = installsOf(ready);
  const datasetColumns: DenseColumn<ReadyDataset>[] = [
    { key: "id", header: "Dataset", primary: true, cell: (row) => <Text variant="mono" tone={stale ? "muted" : undefined}>{row.id}</Text> },
    { key: "hash", header: "Hash", means: "content hash, short", cell: (row) => <Text variant="mono" tone={stale || row.hash === null ? "muted" : undefined}>{shortHash(row.hash)}</Text> },
    { key: "main", header: "Main's hash", drop: 1, cell: (row) => <Text variant="mono" tone="muted">{shortHash(row.main_hash)}</Text> },
    { key: "size", header: "Size", align: "end", cell: (row) => <Text variant="number" tone={stale ? "muted" : undefined}>{formatBytes(row.size_bytes)}</Text> },
    { key: "match", header: "Compared with the main", cell: (row) => <Match {...DATASET_MATCH[row.match]} unverifiable={stale} /> },
    { key: "note", header: "Note", clip: true, drop: 2, full: (row) => datasetNote(row.match, row.size_bytes) ?? "", cell: (row) => <Text size="sm" tone="muted">{datasetNote(row.match, row.size_bytes) ?? ""}</Text> },
  ];
  const pluginColumns: DenseColumn<ReadyPlugin>[] = [
    { key: "id", header: "Plugin", primary: true, cell: (row) => <PluginCell row={row} muted={stale} /> },
    { key: "version", header: "On the worker", cell: (row) => <Text variant="mono" tone={stale || row.version === null ? "muted" : undefined}>{row.version ?? "none"}</Text> },
    { key: "main", header: "On the main", cell: (row) => <Text variant="mono" tone="muted">{row.main_version}</Text> },
    { key: "match", header: "Compared with the main", cell: (row) => <Match {...PLUGIN_MATCH[row.match]} unverifiable={stale} /> },
  ];
  return (
    <Card title="Readiness">
      <Stack gap={3}>
        <Text tone="muted" size="sm">
          {`What vth nodes ready returned ${formatAgo(ready.checked_at, now)}: ${plural(counts.datasets, "dataset")} and ${plural(counts.plugins, "plugin")} match the main; ${counts.missing} ${counts.missing === 1 ? "dataset differs or is" : "datasets differ or are"} missing, ${counts.behind} ${counts.behind === 1 ? "plugin needs" : "plugins need"} an install. Placement refuses a job that needs what is missing, and says why.`}
        </Text>
        {stale ? (
          <Notice tone="warning" title={`Unverifiable: ${worker.name} does not answer`}>
            {`Readiness as of its last check, ${formatDateTime(ready.checked_at)} (${formatAgo(ready.checked_at, now)}). It may have changed since.`}
          </Notice>
        ) : null}
        <DenseTable label={`Datasets on ${worker.name}`} columns={datasetColumns} rows={ready.datasets} rowKey={(row) => row.id} />
        <DenseTable label={`Plugins on ${worker.name}`} columns={pluginColumns} rows={ready.plugins} rowKey={(row) => row.id} />
        {installs.length > 0 && worker.state !== "revoked" ? (
          <Stack gap={2}>
            <Text weight="medium">{`Install at ${worker.name}'s own console`}</Text>
            <Text tone="muted" size="sm">
              Plugins on a worker are installed by a person at its console: the main refuses to install them from here. Run these there, then Check now.
            </Text>
            {installs.map((command) => (
              <CopyCode key={command} label="Install command" value={command} copied={copied === command} onCopy={() => onCopy(command)} />
            ))}
          </Stack>
        ) : null}
      </Stack>
    </Card>
  );
}

function Jobs({ jobs, name, onOpen }: { jobs: readonly Job[]; name: string; onOpen: (id: string) => void }) {
  const now = useNow();
  const columns: DenseColumn<Job>[] = [
    { key: "id", header: "Job", primary: true, cell: (row) => <Text variant="mono">{row.id}</Text> },
    { key: "command", header: "Command", clip: true, full: (row) => row.command, cell: (row) => <Text variant="mono" size="sm">{row.command}</Text> },
    { key: "state", header: "State", cell: (row) => <JobStateChip state={row.stop ?? row.state} /> },
    { key: "started", header: "Started", drop: 2, cell: (row) => <Text tone="muted">{row.started_at ? formatAgo(row.started_at, now) : "not yet"}</Text> },
    { key: "duration", header: "Duration", align: "end", drop: 1, cell: (row) => <Text variant="number">{jobDuration(row, now)}</Text> },
    { key: "attempt", header: "Attempt", align: "end", cell: (row) => <Text variant="number">{attemptText(row)}</Text> },
  ];
  const running = jobs.filter((one) => one.state === "running").length;
  return (
    <Card title="Jobs">
      {jobs.length === 0 ? (
        <EmptyState icon="terminal" title="No job yet" headingLevel={3}>
          <Text tone="muted">{`Jobs placed on ${name} show here: running ones first, then the recent ones.`}</Text>
        </EmptyState>
      ) : (
        <Stack gap={2}>
          <Text tone="muted" size="sm">{`${running} running, ${jobs.length - running} recent. A job opens with its attempts and placement.`}</Text>
          <DenseTable label={`Jobs on ${name}`} columns={columns} rows={jobs} rowKey={(row) => row.id} onOpen={(row) => onOpen(row.id)} openLabel={(row) => `Open job ${row.id}`} />
        </Stack>
      )}
    </Card>
  );
}

function MainPage(props: WorkerDetailViewProps & { main: MainNode; jobs: Job[]; schedules: PlacedSchedule[] | null; remote: boolean }) {
  const { main } = props;
  return (
    <Screen title={main.name} subtitle={`The main at ${main.url}`} back={{ label: "Workers", onPress: props.onWorkers }}>
      <Stack gap={3}>
        <Stack direction="row" gap={2} align="center" wrap>
          <Badge label="Main" tone="info" icon="server" />
          <Text>{props.remote ? "This is the main the remote is paired to." : "This is the main: this machine."}</Text>
        </Stack>
        <Notice tone="info" title="Runs on the main only">
          {`${MAIN_IS} It cannot be revoked; live trading, accounts and keys never leave it.`}
        </Notice>
        <Card title="Facts">
          <KeyValue
            items={[
              { label: "Address", value: main.url, mono: true },
              { label: "Node id", value: main.id, mono: true },
              { label: "Version", value: main.version, mono: true },
              { label: "Protocol", value: `speaks ${protocolWords(main.protocol)}` },
              { label: "OS", value: main.os },
              { label: "Accepts workers", value: `that speak ${protocolWords(main.accepts)}` },
              { label: "Datasets", value: `${main.datasets}, the source of truth` },
              { label: "Plugins", value: `${main.plugins}, the source of truth` },
            ]}
          />
        </Card>
        <PlacedSchedules schedules={props.schedules} name={main.name} worker={null} onOpen={props.onOpenSchedule} />
        <Jobs jobs={props.jobs} name={main.name} onOpen={props.onOpenJob} />
      </Stack>
    </Screen>
  );
}
