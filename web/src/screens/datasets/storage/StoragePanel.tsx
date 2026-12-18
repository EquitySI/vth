import type { ScreenState } from "../../../design/contract/common";
import type { DataSettingKey, DataSettingsView } from "../../../design/contract/settings";
import {
  BareField,
  Button,
  Card,
  Dialog,
  Heading,
  Meter,
  Notice,
  SettingList,
  SettingRow,
  Skeleton,
  Stack,
  Text,
  TextField,
} from "../../../design/primitives";
import { ErrorNotice } from "../../overview/ErrorNotice";
import { plural } from "../../shared/format";
import {
  BYTES_PER_MB,
  aboveHalf,
  changeOf,
  countersLine,
  fieldOf,
  headline,
  parseWhole,
  processLine,
  processName,
  rangeHint,
  setByText,
  wholeMb,
  type Box,
  type DataUi,
} from "../../settings/data";

// The Storage panel of the datasets page (S-38, PC only): what the data cache holds in each process, its budget,
// the Clear button and the limits of the SQL box. A value the environment sets is read only here. The list of
// what is cached is the datasets table itself, so the panel does not repeat it.

/** Everything a person can do in the panel. The container wires each to the API. */
export interface StorageActions {
  onType: (key: DataSettingKey, text: string) => void;
  /** Save the budget, or the two limits of the SQL box. */
  onSave: (box: Box) => void;
  onRetry: () => void;
  /** "Clear": opens the question. */
  onAskClear: () => void;
  onCancelClear: () => void;
  /** Yes, empty the cache of the process that answers. */
  onClear: () => void;
  /** Close the panel. */
  onClose: () => void;
}


/** What is typed and saved (the settings page's rules), and whether the question before Clear is open. */
export type StorageUi = DataUi & { asking: boolean };

export interface StoragePanelProps {
  state: ScreenState<DataSettingsView>;
  ui: StorageUi;
  actions: StorageActions;
}

export function StoragePanel({ state, ui, actions }: StoragePanelProps) {
  const view = state.data;
  return (
    <Card
      title="Storage"
      padding={3}
      actions={<Button size="sm" variant="ghost" icon="close" label="Close Storage" onPress={actions.onClose} />}
    >
      <Body state={state} ui={ui} actions={actions} />
      {view && ui.asking ? <ClearCacheDialog view={view} actions={actions} /> : null}
    </Card>
  );
}

function Body({ state, ui, actions }: StoragePanelProps) {
  if (state.status === "loading") {
    return <Skeleton label="Loading the data in memory" shape="rows" rows={4} slow={state.slow} />;
  }
  const view = state.data;
  if (!view) {
    return state.error ? <ErrorNotice title="The data in memory did not load" error={state.error} onRetry={actions.onRetry} /> : null;
  }
  return (
    <Stack gap={3}>
      {state.stale && state.error ? (
        <ErrorNotice tone="warning" title="The data in memory could not be read again" error={state.error} onRetry={actions.onRetry} />
      ) : null}
      <Memory view={view} />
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
      <Text size="sm" tone="muted">
        A process keeps the data it read, so the next run does not read it from disk again.
      </Text>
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

interface BoxProps {
  view: DataSettingsView;
  ui: DataUi;
  actions: StorageActions;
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
        onChange={(text) => actions.onType(name, text)}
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
        <Button size="sm" label={label} busy={saving} disabled={change === null || ui.saving !== null} onPress={() => actions.onSave(box)} />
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
function ClearCacheDialog({ view, actions }: { view: DataSettingsView; actions: StorageActions }) {
  const answering = view.status.processes.find((item) => item.answering);
  if (!answering) {
    return null;
  }
  return (
    <Dialog
      title="Clear the cache?"
      icon="database"
      onClose={actions.onCancelClear}
      actions={
        <>
          <Button variant="secondary" label="Cancel" onPress={actions.onCancelClear} />
          <Button variant="primary" label="Clear the cache" onPress={actions.onClear} />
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
