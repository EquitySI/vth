import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { DatasetRow } from "../../design/contract/datasets";
import {
  Badge,
  Button,
  DenseTable,
  EmptyState,
  Notice,
  ProgressBar,
  Screen,
  SearchField,
  Select,
  Skeleton,
  Stack,
  StateDot,
  Text,
  type DenseColumn,
} from "../../design/primitives";
import { formatCount } from "../shared/format";
import { actionLabel, actionsOf, STATUS_TONE, statusText, type RowAction } from "./entries";
import { formatBytes, formatMegabytes, formatRange, missingOf, venueFull, venueLabel } from "./format";
import { ALL, countsOf, emptyText, filtered, KINDS, optionsOf, shown, STATES, symbolsText, type ListView, type SortColumn } from "./list";
import type { DatasetsData, ListModel } from "./model";

// S-12: one list of every dataset file and every broker market at 1m and 1d, downloaded or not (D-122, D-131), with its
// venue, state and memory. Its filters and sort are the address's. The PC downloads, refreshes, exports and deletes.

export interface DatasetsHandlers {
  onView: (change: Partial<ListView>, options?: { replace?: boolean }) => void;
  onRow: (action: RowAction, row: DatasetRow) => unknown;
  onDownloadNew: () => void;
  onImport: () => void;
  onSample: () => unknown;
  onRetry: () => void;
  onDismiss: () => void;
}

export interface DatasetsViewProps extends DatasetsHandlers {
  state: ScreenState<DatasetsData>;
  model: ListModel;
  view: ListView;
  /** What is working: "<action> <id>" of a row whose button is busy. */
  busy: readonly string[];
  /** The dialog or the row action that sits over the list. */
  children?: ReactNode;
}

const dash = (text: string | null) => text ?? "-";

function Symbols({ row }: { row: DatasetRow }) {
  const missing = row.kind === "market" && row.file !== null ? missingOf(row).length : 0;
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Text size="sm" variant="number" nowrap>
        {row.kind === "market" && row.listed.length === 0 && row.file === null ? "-" : symbolsText(row)}
      </Text>
      {missing > 0 ? <Badge label={`${missing} missing`} tone="warning" quiet /> : null}
    </Stack>
  );
}

function State({ row, fresh }: { row: DatasetRow; fresh: boolean }) {
  return (
    <Stack gap={1} align={row.state === "downloading" ? undefined : "start"}>
      <Stack direction="row" gap={2} align="center">
        {row.state === "downloaded" || row.state === "failed" ? (
          <Badge label={statusText(row)} tone={STATUS_TONE[row.state]} quiet={row.state === "downloaded"} />
        ) : (
          <Text size="sm" variant="number" tone={row.state === "not_downloaded" ? "muted" : "default"} nowrap>
            {statusText(row)}
          </Text>
        )}
        {row.live ? <Badge label="Live" tone="success" dot quiet /> : null}
        {fresh ? <Badge label="New" tone="info" quiet /> : null}
      </Stack>
      {row.state === "downloading" ? <ProgressBar label={`Download of ${row.id}`} value={(row.job?.percent ?? 0) / 100} /> : null}
    </Stack>
  );
}

function Memory({ row }: { row: DatasetRow }) {
  if (row.memory_bytes === null) {
    return (
      <Text size="sm" variant="number" tone="muted" nowrap>
        -
      </Text>
    );
  }
  return (
    <Stack direction="row" gap={2} align="center" justify="end">
      <Text size="sm" variant="number" nowrap>
        {formatMegabytes(row.memory_bytes)}
      </Text>
      {row.cached ? <StateDot label="In the data cache" /> : null}
    </Stack>
  );
}

function Actions({ row, props }: { row: DatasetRow; props: DatasetsViewProps }) {
  const actions = actionsOf(row);
  return (
    <Stack direction="row" gap={1} align="center" justify="end" wrap>
      {actions.map((action) => {
        const label = actionLabel(row, action);
        const working = props.busy.includes(`${action} ${row.id}`);
        return (
          <Button
            key={action}
            size="sm"
            variant={action === "download" ? "secondary" : action === "delete" ? "danger" : "ghost"}
            label={label}
            context={row.id}
            busy={working}
            disabled={working}
            onPress={() => props.onRow(action, row)}
          />
        );
      })}
    </Stack>
  );
}

function Table({ rows, props }: { rows: DatasetRow[]; props: DatasetsViewProps }) {
  const { view } = props;
  const text = (value: string, muted = false) => (
    <Text size="sm" variant="number" tone={muted ? "muted" : "default"} nowrap>
      {value}
    </Text>
  );
  const columns: DenseColumn<DatasetRow>[] = [
    {
      key: "dataset",
      header: "Dataset",
      share: 17,
      primary: true,
      sortable: true,
      cell: (row) => (
        <Stack gap={1}>
          <Text size="sm" weight="medium" nowrap>
            {row.id}
          </Text>
          {row.state === "failed" && row.error ? (
            <Text size="xs" tone="danger">
              {row.error}
            </Text>
          ) : null}
          {row.kind === "market" && row.listed.length === 0 && row.file === null ? (
            <Text size="xs" tone="muted">
              List not made yet: it is made at the first download
            </Text>
          ) : null}
        </Stack>
      ),
    },
    {
      key: "venue",
      header: "Venue",
      share: 15,
      sortable: true,
      cell: (row) => (
        <span title={venueFull(row)}>
          <Text size="sm" nowrap tone={venueLabel(row) === "Unknown venue" ? "muted" : "default"}>
            {venueLabel(row)}
          </Text>
        </span>
      ),
    },
    { key: "bar", header: "Bar", share: 5, sortable: true, cell: (row) => text(row.interval) },
    { key: "symbols", header: "Symbols", share: 11, sortable: true, cell: (row) => <Symbols row={row} /> },
    { key: "end", header: "Range", share: 14, sortable: true, drop: 1, cell: (row) => text(formatRange(row.start, row.end)) },
    { key: "size", header: "Size", share: 6, align: "end", sortable: true, drop: 2, cell: (row) => text(dash(row.size_bytes === null ? null : formatBytes(row.size_bytes)), true) },
    { key: "memory", header: "Memory", share: 8, align: "end", sortable: true, drop: 2, cell: (row) => <Memory row={row} /> },
    { key: "state", header: "State", share: 11, sortable: true, cell: (row) => <State row={row} fresh={props.model.fresh.includes(row.id)} /> },
    { key: "action", header: "Action", share: 13, align: "end", control: true, cell: (row) => <Actions row={row} props={props} /> },
  ];
  return (
    <DenseTable
      label="Datasets"
      columns={columns}
      rows={rows}
      rowKey={(row) => row.id}
      sort={{
        key: view.sort === "" ? null : view.sort,
        asc: view.dir !== "desc",
        onSort: (key) => props.onView(view.sort === key ? { dir: view.dir === "desc" ? "asc" : "desc" } : { sort: key as SortColumn, dir: "asc" }),
      }}
    />
  );
}

const labelOf = (value: string, words: Record<string, string>) => words[value] ?? value;

const STATE_WORDS: Record<string, string> = { downloaded: "Downloaded", not_downloaded: "Not downloaded", downloading: "Downloading", failed: "Failed" };
const KIND_WORDS: Record<string, string> = { market: "Broker market", venue: "One venue", panel: "Panel", import: "Import", sample: "Sample" };

function Filters({ items, props }: { items: DatasetRow[]; props: DatasetsViewProps }) {
  const { view, onView } = props;
  const { venues, intervals } = optionsOf(items);
  const pick = (name: keyof ListView) => (value: string) => onView({ [name]: value });
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <SearchField label="Search datasets" value={view.q} onChange={(q) => onView({ q }, { replace: true })} />
      <Select
        inline
        label="State"
        value={view.state}
        options={[{ value: ALL, label: "All" }, ...STATES.map((value) => ({ value, label: labelOf(value, STATE_WORDS) }))]}
        onChange={pick("state")}
      />
      <Select inline label="Venue" value={view.venue} options={[{ value: ALL, label: "All" }, ...venues.map((value) => ({ value, label: value }))]} onChange={pick("venue")} />
      <Select inline label="Bar" value={view.interval} options={[{ value: ALL, label: "All" }, ...intervals.map((value) => ({ value, label: value }))]} onChange={pick("interval")} />
      <Select
        inline
        label="Kind"
        value={view.kind}
        options={[{ value: ALL, label: "All" }, ...KINDS.map((value) => ({ value, label: labelOf(value, KIND_WORDS) }))]}
        onChange={pick("kind")}
      />
    </Stack>
  );
}

export function DatasetsView(props: DatasetsViewProps) {
  const { state, model, view } = props;

  if (state.status === "loading") {
    return (
      <Screen title="Datasets">
        <Skeleton label="Loading datasets" shape="table" rows={10} slow={state.slow} />
      </Screen>
    );
  }
  if (state.status === "error" && !state.data) {
    return (
      <Screen title="Datasets">
        <Notice tone="danger" title="The datasets did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          {state.error?.message ?? "The server did not answer."}
        </Notice>
      </Screen>
    );
  }

  const items = state.data?.items ?? [];
  const rows = shown(items, view);
  const counts = countsOf(items);
  const failed = items.filter((row) => row.state === "failed" && row.error);

  return (
    <Screen
      title="Datasets"
      subtitle={`${formatCount(counts.downloaded)} downloaded, ${formatCount(counts.notDownloaded)} not downloaded, ${formatBytes(counts.bytes)} on disk`}
      aside={
        <Stack direction="row" gap={2} align="center" wrap>
          <Button variant="secondary" icon="flask" label="Sample data" onPress={props.onSample} />
          <Button variant="secondary" icon="upload" label="Import a file" popup="dialog" onPress={props.onImport} />
          <Button variant="primary" icon="download" label="Download new data" onPress={props.onDownloadNew} />
        </Stack>
      }
    >
      <Stack gap={3}>
        {state.stale && state.error ? (
          <Notice tone="warning" title="The list could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
            {`${state.error.message} The list below is from the last time it loaded.`}
          </Notice>
        ) : null}
        {model.announcement ? (
          <Notice tone={model.announcement.tone} title={model.announcement.text} secondaryAction={{ label: "Dismiss", onPress: props.onDismiss }} />
        ) : null}
        {failed.length > 0 && model.announcement === null
          ? failed.map((row) => (
              <Notice key={row.id} tone="danger" title={`${row.id}: the download failed`}>
                {row.error}
              </Notice>
            ))
          : null}
        <Filters items={items} props={props} />
        {rows.length === 0 ? (
          <EmptyState
            title={items.length === 0 ? "No datasets" : emptyText(view)}
            {...(items.length === 0
              ? { action: { label: "Download new data", onPress: props.onDownloadNew } }
              : filtered(view)
                ? { action: { label: "Show every dataset", onPress: () => props.onView({ state: ALL, venue: ALL, interval: ALL, kind: ALL, q: "" }) } }
                : {})}
          >
            {items.length === 0 ? "Download data or run `vth data sample`." : undefined}
          </EmptyState>
        ) : (
          <Table rows={rows} props={props} />
        )}
        {props.children}
      </Stack>
    </Screen>
  );
}
