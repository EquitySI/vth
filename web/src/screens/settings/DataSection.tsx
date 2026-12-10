import type { ScreenState } from "../../design/contract/common";
import type { CacheEntry, CacheProcess, DataSettingKey, DataSettingsView } from "../../design/contract/settings";
import {
  BareField,
  Button,
  DenseTable,
  Dialog,
  EmptyState,
  Heading,
  Meter,
  Notice,
  SettingList,
  SettingRow,
  SettingSection,
  Skeleton,
  Stack,
  Text,
  TextField,
  type DenseColumn,
} from "../../design/primitives";
import { formatMegabytes } from "../datasets/format";
import { ErrorNotice } from "./ErrorNotice";
import { formatCount, plural } from "../shared/format";
import {
  BYTES_PER_MB,
  aboveHalf,
  changeOf,
  countersLine,
  evictionOrder,
  fieldOf,
  hasEntries,
  headline,
  localTime,
  parseWhole,
  periodOf,
  processLine,
  processName,
  rangeHint,
  setByText,
  wholeMb,
  type Box,
  type DataUi,
} from "./data";
import type { SettingsActions } from "./SettingsActions";

// The Data section of Settings (S-38, PC only): what the data cache holds in each process, its budget, and the
// limits of the SQL box. A value the environment sets is read only here.

export interface DataSectionProps {
  state: ScreenState<DataSettingsView | null>;
  ui: DataUi;
  actions: SettingsActions;
  /** The address names this section. */
  current: boolean;
}

export function DataSection({ state, ui, actions, current }: DataSectionProps) {
  return (
    <SettingSection id="data" title="Data" note="A process keeps the data it read, so the next run does not read it from disk again." current={current}>
      <Body state={state} ui={ui} actions={actions} />
    </SettingSection>
  );
}

function Body({ state, ui, actions }: Omit<DataSectionProps, "current">) {
  if (state.status === "loading") {
    return <Skeleton label="Loading the data in memory" shape="rows" rows={4} slow={state.slow} />;
  }
  const view = state.data;
  if (!view) {
    return state.error ? <ErrorNotice title="The data in memory did not load" error={state.error} onRetry={actions.onDataRetry} /> : null;
  }
  return (
    <Stack gap={3}>
      {state.stale && state.error ? (
        <ErrorNotice tone="warning" title="The data in memory could not be read again" error={state.error} onRetry={actions.onDataRetry} />
      ) : null}
      <Memory view={view} />
      <Entries view={view} ui={ui} actions={actions} />
      <Budget view={view} ui={ui} actions={actions} />
      <SqlBox view={view} ui={ui} actions={actions} />
    </Stack>
  );
}

function Memory({ view }: { view: DataSettingsView }) {
  const { budget_bytes, processes } = view.status;
  const answering = processes.find((item) => item.answering);
  return (
    <Stack gap={2}>
      <Text weight="medium">{headline(view)}</Text>
      {budget_bytes === 0 ? (
        <Text size="sm" tone="muted">
          The budget is 0, so the cache is off: every run reads from disk.
        </Text>
      ) : (
        <SettingList>
          {processes.map((item) => (
            <SettingRow key={item.pid} label={processLine(item)}>
              <Meter
                label={`Memory of ${processName(item)}`}
                value={item.used_bytes / BYTES_PER_MB}
                max={item.budget_bytes / BYTES_PER_MB}
                text={`${wholeMb(item.used_bytes)} of ${wholeMb(item.budget_bytes)}`}
              />
            </SettingRow>
          ))}
        </SettingList>
      )}
      {answering ? <Text size="sm">{countersLine(answering)}</Text> : null}
      {answering && answering.too_large > 0 ? (
        <Text size="sm" tone="muted">
          A dataset larger than the budget is not kept: it is read from disk, and the notice of its run names it.
        </Text>
      ) : null}
    </Stack>
  );
}

const COLUMNS: DenseColumn<CacheEntry>[] = [
  { key: "dataset", header: "Dataset", primary: true, clip: true, full: (entry) => entry.dataset, cell: (entry) => <Text variant="mono">{entry.dataset}</Text> },
  { key: "symbols", header: "Symbols", align: "end", drop: 1, cell: (entry) => formatCount(entry.symbols) },
  { key: "rows", header: "Rows", align: "end", drop: 2, cell: (entry) => formatCount(entry.rows) },
  { key: "period", header: "Period", means: "UTC", drop: 2, cell: periodOf },
  { key: "size", header: "Size", align: "end", cell: (entry) => formatMegabytes(entry.bytes) },
  { key: "hits", header: "Hits", align: "end", drop: 1, cell: (entry) => formatCount(entry.hits) },
  { key: "used", header: "Last used", means: "local time", cell: (entry) => localTime(entry.last_used) },
];

function Held({ item, shown, onOpen }: { item: CacheProcess; shown: number; onOpen: (dataset: string) => void }) {
  const entries = evictionOrder(item.entries);
  const rows = entries.slice(0, shown);
  return (
    <Stack gap={1}>
      <Text size="sm" weight="medium">{`${processName(item)}: ${plural(entries.length, "dataset")}`}</Text>
      <DenseTable
        label={`Datasets held by ${processName(item)}, the next to go first`}
        columns={COLUMNS}
        rows={rows}
        rowKey={(entry) => entry.fingerprint + entry.dataset}
        onOpen={(entry) => onOpen(entry.dataset)}
        openLabel={(entry) => `Open the dataset ${entry.dataset}`}
      />
      {entries.length > rows.length ? (
        <Text size="sm" tone="muted">{`Showing ${rows.length} of ${entries.length}`}</Text>
      ) : null}
    </Stack>
  );
}

function Entries({ view, ui, actions }: { view: DataSettingsView; ui: DataUi; actions: SettingsActions }) {
  const holding = view.status.processes.filter((item) => item.entries.length > 0);
  const more = holding.some((item) => item.entries.length > ui.shown);
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="center" wrap>
        <Heading level={3}>Entries</Heading>
        {hasEntries(view) ? (
          <Text size="sm" tone="muted">
            In the order they would be removed: the least recently used first.
          </Text>
        ) : null}
      </Stack>
      {hasEntries(view) ? (
        holding.map((item) => <Held key={item.pid} item={item} shown={ui.shown} onOpen={actions.onOpenDataset} />)
      ) : (
        <EmptyState icon="database" title="Nothing in memory">
          <Text tone="muted">A dataset is kept here after a backtest reads it.</Text>
        </EmptyState>
      )}
      {more ? (
        <Stack direction="row" justify="center">
          <Button label="Show more" variant="secondary" size="sm" onPress={actions.onMoreCached} />
        </Stack>
      ) : null}
    </Stack>
  );
}

interface BoxProps {
  view: DataSettingsView;
  ui: DataUi;
  actions: SettingsActions;
}

function Field({ view, ui, actions, name, label, unit }: BoxProps & { name: DataSettingKey; label: string; unit: string }) {
  const field = fieldOf(ui, view, name);
  return (
    <BareField>
      <TextField
        label={label}
        value={field.text}
        suffix={unit}
        inputMode="numeric"
        readOnly={field.readOnly}
        disabled={ui.saving !== null}
        error={field.error ?? undefined}
        onChange={(text) => actions.onDataType(name, text)}
      />
    </BareField>
  );
}

function SetBy({ view, name }: { view: DataSettingsView; name: DataSettingKey }) {
  return view.from[name] === "env" ? (
    <Text size="sm" tone="muted">
      {setByText(name)}
    </Text>
  ) : null;
}

/** The Save of a box and what became of it. */
function Save({ view, ui, actions, box, label, done }: BoxProps & { box: Box; label: string; done: string }) {
  const change = changeOf(ui, view, box);
  const saving = ui.saving === box;
  return (
    <Stack gap={2}>
      <Stack direction="row" gap={3} align="center" wrap>
        <Button size="sm" label={label} busy={saving} disabled={change === null || ui.saving !== null} onPress={() => actions.onDataSave(box)} />
        <Text size="sm" tone="muted" announce>
          {saving ? "Saving..." : change === null ? "" : "Not saved yet"}
        </Text>
      </Stack>
      {ui.saved === box ? (
        <Notice tone="success" title="Saved">
          {done}
        </Notice>
      ) : null}
      {ui.failure?.box === box ? (
        <Notice tone="danger" title="Not saved">
          {ui.failure.message}
        </Notice>
      ) : null}
    </Stack>
  );
}

function Budget({ view, ui, actions }: BoxProps) {
  const field = fieldOf(ui, view, "cache_budget_mb");
  const { machine_bytes } = view.status;
  const mb = parseWhole(field.text);
  const answering = view.status.processes.find((item) => item.answering);
  return (
    <Stack gap={2}>
      <Heading level={3}>Budget</Heading>
      <SettingList>
        <SettingRow label="Budget per process" hint={rangeHint("cache_budget_mb")}>
          <Field view={view} ui={ui} actions={actions} name="cache_budget_mb" label="Budget per process in MB" unit="MB" />
          {machine_bytes === null ? null : <Text size="sm" tone="muted">{`This PC has ${wholeMb(machine_bytes)} of memory.`}</Text>}
          <SetBy view={view} name="cache_budget_mb" />
          {mb !== null && aboveHalf(mb, machine_bytes) ? (
            <Notice tone="warning" title="More than half of this PC's memory">
              The value is kept as you set it. Each process may hold that much.
            </Notice>
          ) : null}
          {field.readOnly ? null : (
            <Save
              view={view}
              ui={ui}
              actions={actions}
              box="budget"
              label="Save budget"
              done="A lower budget removes data from the server at once, and from other processes at their next command."
            />
          )}
        </SettingRow>
        <SettingRow label="Clear the cache" hint="Empties the cache of the process that answers. Nothing is deleted from disk.">
          <Stack direction="row">
            <Button
              size="sm"
              variant="secondary"
              icon="trash"
              label="Clear"
              busy={ui.clearing}
              disabled={ui.clearing || !answering || answering.entries.length === 0}
              onPress={actions.onAskClear}
            />
          </Stack>
          {ui.clearFailure ? (
            <Notice tone="danger" title="The cache was not cleared">
              {ui.clearFailure}
            </Notice>
          ) : null}
        </SettingRow>
      </SettingList>
    </Stack>
  );
}

function SqlBox({ view, ui, actions }: BoxProps) {
  const editable = view.from.sql_timeout_s !== "env" || view.from.sql_memory_mb !== "env";
  return (
    <Stack gap={2}>
      <Heading level={3}>SQL box</Heading>
      <SettingList>
        <SettingRow label="Time limit of a query" hint={rangeHint("sql_timeout_s")}>
          <Field view={view} ui={ui} actions={actions} name="sql_timeout_s" label="Time limit of a query in seconds" unit="s" />
          <SetBy view={view} name="sql_timeout_s" />
        </SettingRow>
        <SettingRow label="Memory limit of a query" hint={rangeHint("sql_memory_mb")}>
          <Field view={view} ui={ui} actions={actions} name="sql_memory_mb" label="Memory limit of a query in MB" unit="MB" />
          <SetBy view={view} name="sql_memory_mb" />
        </SettingRow>
      </SettingList>
      {editable ? <Save view={view} ui={ui} actions={actions} box="sql" label="Save limits" done="The limits of the SQL box are saved." /> : null}
    </Stack>
  );
}

/** The question before the cache of the answering process is emptied. */
export function ClearCacheDialog({ view, actions }: { view: DataSettingsView; actions: SettingsActions }) {
  const answering = view.status.processes.find((item) => item.answering);
  if (!answering) {
    return null;
  }
  return (
    <Dialog
      title="Clear the cache?"
      icon="database"
      onClose={actions.onCloseDialog}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={actions.onCloseDialog} />
          <Button variant="primary" label="Clear the cache" onPress={actions.onClearCache} />
        </>
      }
    >
      <Stack gap={2}>
        <Text>{`${processName(answering)} drops ${plural(answering.entries.length, "dataset")}, ${wholeMb(answering.used_bytes)}. Other processes keep theirs.`}</Text>
        <Text tone="muted">Nothing is deleted from disk: a run reads the data again when it needs it.</Text>
      </Stack>
    </Dialog>
  );
}
