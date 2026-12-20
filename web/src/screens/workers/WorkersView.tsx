import type { ScreenState } from "../../design/contract/common";
import type { MainLink, WorkerState, WorkersList } from "../../design/contract/workers";
import { WORKER_STATES } from "../../design/contract/workers";
import { Badge, Button, CellFill, CellLine, CellLink, CellText, DataTable, EmptyState, ListToolbar, Notice, Screen, Stack, Text, useColumnChoice, type DataColumn } from "../../design/primitives";
import { WORKER_STATE_LOOK, WorkerStateChip } from "./parts";
import { useNow } from "../shared/clock";
import { formatAgo, formatCount, formatDateTime } from "../shared/format";
import type { WorkerAsk } from "./ask";
import { WorkerAskDialog } from "./WorkerAskDialog";
import {
  MAIN_IS,
  ONLY_AT_MAIN,
  ONLY_AT_MAIN_WHY,
  UNVERIFIABLE,
  WORKER_IS,
  canManage,
  lastSeenFacts,
  lastVerifiedText,
  listed,
  loadText,
  loadWord,
  metaLine,
  osText,
  readinessText,
  rowFlags,
  rowVerbs,
  unverifiableText,
  stateCounts,
  versionText,
  versionWords,
  type WorkerRow,
  type WorkersAddress,
} from "./workers";

// The Workers list (UX-10, PC): this machine, the main, first with its badge, then every compute worker with its state,
// the reason in words, when it was last verified and what was verified then, its version and its load. Whatever could not
// be checked says "unverifiable"; a worker that has not answered yet is "unchecked". A remote sees the same list with no
// Add, Rename or Revoke. A pure view.

export interface WorkersViewProps {
  state: ScreenState<WorkersList>;
  address: WorkersAddress;
  /** What is typed in the search. */
  search: string;
  ask: WorkerAsk;
  /** The gallery draws the dialog's press on its way, and a row's menu open. */
  askBusy?: boolean | undefined;
  menuOpen?: string | undefined;
  /** Rows that changed since the last read (realtime). */
  fresh?: readonly string[] | undefined;
  onSearch: (text: string) => void;
  onStates: (states: WorkerState[]) => void;
  onOpen: (id: string) => void;
  onAdd: () => void;
  /** All jobs of the main (UX-10 W2): a link in the header. */
  onJobs?: (() => void) | undefined;
  onRename: (id: string) => void;
  onRevoke: (id: string) => void;
  onAskName: (text: string) => void;
  onAskTyped: (text: string) => void;
  onAskConfirm: () => unknown;
  onAskClose: () => void;
  onRetry: () => void;
  /** The page's link to its main; left out, it answers. While it does not, the shell's banner says so and the page draws no error of its own. */
  link?: MainLink | undefined;
}

const COLUMNS: { id: string; label: string; locked?: boolean }[] = [
  { id: "name", label: "Name", locked: true },
  { id: "state", label: "State", locked: true },
  { id: "reason", label: "Reason" },
  { id: "verified", label: "Last verified" },
  { id: "version", label: "Version" },
  { id: "os", label: "OS" },
  { id: "ready", label: "Datasets and plugins" },
  { id: "load", label: "Load" },
];

function columns(now: Date, onOpen: (id: string) => void, remote = false, mainVersion = ""): DataColumn<WorkerRow>[] {
  const mainWord = remote ? "The main" : "This machine";
  return [
    {
      id: "name",
      label: "Name",
      priority: 1,
      minWidth: 180,
      sortable: false,
      primary: true,
      title: (row) => row.name,
      render: (row, cell) => (
        <CellLine>
          <CellLink mono keep tab={cell.tab} label={`Open ${row.name}`} onPress={() => onOpen(row.id)}>
            {row.name}
          </CellLink>
          {row.kind === "main" ? <Badge label="Main" tone="info" icon="server" /> : null}
          {row.kind === "worker" ? rowFlags(row.worker).slice(0, 1).map((flag) => <Badge key={flag.label} label={flag.label} tone={flag.tone} dot />) : null}
        </CellLine>
      ),
    },
    {
      id: "state",
      label: "State",
      priority: 1,
      width: 136,
      title: (row) => (row.kind === "main" ? mainWord : WORKER_STATE_LOOK[row.worker.state].label),
      render: (row, cell) =>
        row.kind === "main" ? <Badge label={mainWord} tone="success" dot /> : <WorkerStateChip state={row.worker.state} reason={row.worker.reason} tab={cell.tab} />,
    },
    {
      id: "reason",
      label: "Reason",
      priority: 2,
      minWidth: 200,
      title: (row) => (row.kind === "main" ? (remote ? "The main this remote is paired to" : "This is the main") : row.worker.reason),
      render: (row) => (
        <CellText tone={row.kind === "worker" && row.worker.state !== "connected" ? "muted" : undefined}>
          {row.kind === "main" ? (remote ? "The main this remote is paired to" : "This is the main") : row.worker.reason}
        </CellText>
      ),
    },
    {
      id: "verified",
      label: "Last verified",
      priority: 2,
      width: 116,
      title: (row) => (row.kind === "main" ? mainWord : row.worker.last_verified ? formatDateTime(row.worker.last_verified) : "Never verified"),
      render: (row) => <CellText tone={row.kind === "worker" && !row.worker.facts_current ? "muted" : undefined}>{row.kind === "main" ? "now" : lastVerifiedText(row.worker.last_verified, now)}</CellText>,
    },
    {
      id: "version",
      label: "Version",
      priority: 2,
      width: 104,
      title: (row) => (row.kind === "main" ? row.main.version : (lastSeenFacts(row.worker, now) ?? versionWords(row.worker.facts.version, mainVersion) ?? versionText(row.worker))),
      render: (row) => {
        if (row.kind === "main") {
          return <CellText mono>{row.main.version}</CellText>;
        }
        const text = versionText(row.worker);
        const tone = row.worker.state === "incompatible" ? "danger" : row.worker.facts_current ? undefined : "muted";
        return (
          <CellText mono={row.worker.facts.version !== null} tone={tone}>
            {text}
          </CellText>
        );
      },
    },
    {
      id: "os",
      label: "OS",
      priority: 3,
      width: 168,
      title: (row) => (row.kind === "main" ? row.main.os : osText(row.worker)),
      render: (row) => <CellText tone={row.kind === "worker" && row.worker.facts.os === null ? "muted" : undefined}>{row.kind === "main" ? row.main.os : osText(row.worker)}</CellText>,
    },
    {
      id: "ready",
      label: "Datasets and plugins",
      priority: 2,
      width: 176,
      hint: "What the worker last answered to vth nodes ready",
      title: (row) => (row.kind === "main" ? "The source of truth" : (lastSeenFacts(row.worker, now) ?? readinessText(row.worker))),
      render: (row) => {
        if (row.kind === "main") {
          return <CellText>{`${formatCount(row.main.datasets)} datasets, ${formatCount(row.main.plugins)} plugins`}</CellText>;
        }
        const text = readinessText(row.worker, now);
        const tone = row.worker.state === "revoked" || row.worker.state === "checking" ? "muted" : text === UNVERIFIABLE ? "warning" : row.worker.facts_current ? undefined : "muted";
        return <CellText tone={tone}>{text}</CellText>;
      },
    },
    {
      id: "load",
      label: "Load",
      align: "end",
      priority: 1,
      width: 112,
      hint: "Jobs running of how many it runs at once",
      title: (row) => (row.kind === "main" ? loadText(row.main.load) : (unverifiableText(row.worker) ?? loadWord(row.worker))),
      render: (row) => {
        const unverifiable = row.kind === "worker" ? unverifiableText(row.worker) : null;
        if (unverifiable) {
          return <CellText tone="warning">{unverifiable}</CellText>;
        }
        const load = row.kind === "main" ? row.main.load : row.worker.load;
        if (!load) {
          return <CellText tone={row.kind === "worker" && row.worker.state === "offline" ? "warning" : "muted"}>{row.kind === "worker" ? loadWord(row.worker) : ""}</CellText>;
        }
        return <CellFill ratio={load.capacity ? load.running / load.capacity : 0}>{loadText(load)}</CellFill>;
      },
    },
  ];
}

export function WorkersView(props: WorkersViewProps) {
  const { state, address } = props;
  const now = useNow();
  const choice = useColumnChoice("workers");
  const data = state.data;

  if (state.status === "loading" || (!data && state.status !== "error")) {
    return (
      <Screen title="Workers" subtitle="Reading the workers">
        <Stack gap={2}>
          <ListToolbar label="Search and filter the workers" search={{ label: "Search workers", placeholder: "Name, address, version or OS", value: "", onChange: props.onSearch }} />
          <DataTable label="Workers" columns={columns(now, props.onOpen)} rows={[]} rowKey={(row) => row.id} choice={choice} loading slow={state.slow} />
        </Stack>
      </Screen>
    );
  }
  if (!data) {
    return (
      <Screen title="Workers">
        {props.link && props.link.state !== "connected" ? null : (
          <Notice tone="danger" title="The workers did not load" action={{ label: "Try again", onPress: props.onRetry }}>
            {state.error?.message ?? "The main did not answer."}
          </Notice>
        )}
      </Screen>
    );
  }

  const manage = canManage(data.viewed_from);
  const jobs = props.onJobs ? <Button label="All jobs" icon="terminal" variant="secondary" onPress={props.onJobs} /> : null;
  const add = (
    <Stack direction="row" gap={2}>
      {jobs}
      {manage ? <Button label="Add worker" icon="plus" onPress={props.onAdd} /> : null}
    </Stack>
  );
  const rows = listed(data, { ...address, q: props.search });
  const counts = stateCounts(data.workers);
  const filtered = props.search.trim() !== "" || address.states.length > 0;
  const subtitle = data.viewed_from.from === "remote" ? `${metaLine(data)}. Seen from ${data.viewed_from.remote_name ?? "a remote"}, read only.` : metaLine(data);
  const ask = props.ask;
  const askWorker = ask ? data.workers.find((one) => one.id === ask.id) : undefined;

  return (
    <Screen title="Workers" subtitle={subtitle} aside={add}>
      <Stack gap={3}>
        {props.link && props.link.state !== "connected" ? null : state.stale && state.error ? (
          <Notice tone="warning" title="The workers could not be read again" action={{ label: "Try again", onPress: props.onRetry }}>
            {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
          </Notice>
        ) : null}
        {manage ? null : (
          <Notice tone="info" icon="lock" title={ONLY_AT_MAIN}>
            {ONLY_AT_MAIN_WHY}
          </Notice>
        )}
        {data.workers.length === 0 ? (
          <Stack gap={2}>
            <DataTable label="Workers" columns={columns(now, props.onOpen, false, data.main.version)} rows={rows} rowKey={(row) => row.id} choice={choice} onOpen={(row) => props.onOpen(row.id)} openLabel={(row) => `Open ${row.name}`} />
            <EmptyState icon="server" title="No worker yet" action={manage ? { label: "Add worker", onPress: props.onAdd } : undefined}>
              <Stack gap={1}>
                <Text>This machine runs everything. Add a worker to run backtests and optimizations on another computer.</Text>
                <Text tone="muted" size="sm">
                  {WORKER_IS}
                </Text>
                {manage ? null : <Text size="sm">{ONLY_AT_MAIN}</Text>}
              </Stack>
            </EmptyState>
          </Stack>
        ) : (
          <Stack gap={2}>
            <ListToolbar
              label="Search and filter the workers"
              search={{ label: "Search workers", placeholder: "Name, address, version or OS", value: props.search, onChange: props.onSearch }}
              filters={{
                fields: [
                  {
                    id: "state",
                    label: "State",
                    multi: true,
                    options: WORKER_STATES.map((one) => ({ value: one, label: `${WORKER_STATE_LOOK[one].label} (${counts[one]})` })),
                    values: address.states,
                  },
                ],
                onChange: (_field, values) => props.onStates(values.filter((value): value is WorkerState => (WORKER_STATES as readonly string[]).includes(value))),
                onClear: () => {
                  props.onSearch("");
                  props.onStates([]);
                },
              }}
              count={filtered ? `${formatCount(rows.length)} of ${formatCount(data.workers.length + 1)}` : `${formatCount(data.workers.length + 1)} machines`}
              columns={{
                items: COLUMNS,
                visible: choice.wanted ?? COLUMNS.map((column) => column.id),
                noRoom: choice.noRoom,
                onToggle: (id) => choice.toggle(id, COLUMNS.map((column) => column.id)),
                onReset: choice.reset,
              }}
            />
            <DataTable
              label="Workers"
              columns={columns(now, props.onOpen, !manage, data.main.version)}
              rows={rows}
              rowKey={(row) => row.id}
              choice={choice}
              onOpen={(row) => props.onOpen(row.id)}
              openLabel={(row) => `Open ${row.name}`}
              fresh={props.fresh ? (row) => props.fresh?.includes(row.id) ?? false : undefined}
              menuOpenRow={props.menuOpen}
              rowMenu={(row) => {
                const verbs = rowVerbs(row, data.viewed_from);
                return verbs.length === 0
                  ? []
                  : [
                      {
                        id: "verbs",
                        items: verbs.map((verb) => (verb.id === "revoke" ? { id: verb.id, label: verb.label, icon: "close" as const, danger: true } : { id: verb.id, label: verb.label, icon: "edit" as const })),
                      },
                    ];
              }}
              onRowAction={(row, action) => (action === "rename" ? props.onRename(row.id) : action === "revoke" ? props.onRevoke(row.id) : undefined)}
              copyId={(row) => row.id}
              empty={
                <EmptyState
                  icon="search"
                  title="No worker matches"
                  action={{
                    label: "Clear filters",
                    variant: "secondary",
                    onPress: () => {
                      props.onSearch("");
                      props.onStates([]);
                    },
                  }}
                />
              }
              footer={{ total: rows.length, noun: "machines" }}
            />
            <Text size="sm" tone="muted">
              {`${MAIN_IS} ${WORKER_IS}`}
            </Text>
          </Stack>
        )}
      </Stack>
      <WorkerAskDialog
        ask={ask}
        worker={askWorker}
        taken={[data.main.name, ...data.workers.filter((one) => one.id !== ask?.id && one.state !== "revoked").map((one) => one.name)]}
        running={askWorker?.load?.running ?? 0}
        busy={props.askBusy}
        onName={props.onAskName}
        onTyped={props.onAskTyped}
        onConfirm={props.onAskConfirm}
        onClose={props.onAskClose}
      />
    </Screen>
  );
}
