import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { Dataset } from "../../api/types";
import {
  Badge,
  Dot,
  EmptyState,
  GroupCard,
  GroupList,
  ListDetail,
  Notice,
  PaneProvider,
  Parts,
  Screen,
  Section,
  Skeleton,
  Spinner,
  Text,
  useDevice,
  type GroupRow,
} from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo, plural } from "../shared/format";
import { ErrorText } from "../alphas/parts";
import { OnPcNote } from "../universe-shared/OnPcNote";
import { bySource, formatBytes, formatRange, symbolsText } from "./format";

// S-12 on the phone and tablet (Spec 16 section 18.12): the datasets of the PC by where they came from. A tablet shows
// the dataset it opened beside the list. Downloading, updating and deleting data are the PC's.

export interface DatasetsViewProps {
  state: ScreenState<{ items: Dataset[] }>;
  /** The dataset open beside the list (tablet), by id. */
  open: string | null;
  detail?: ReactNode;
  onOpen: (id: string) => void;
  onRetry: () => void;
}

function appRow(row: Dataset, open: string | null, onOpen: (id: string) => void): GroupRow {
  const range = formatRange(row.start, row.end);
  return {
    id: row.id,
    title: row.id,
    wrap: true,
    second: (
      <Parts
        items={[
          row.valid ? <Dot key="valid" tone="success" label="Valid" /> : <Dot key="valid" tone="danger" label="Invalid" />,
          row.interval,
          symbolsText(row),
          row.live ? <Badge key="live" label="Live" tone="info" quiet /> : null,
        ]}
      />
    ),
    meta: `${range} · ${formatBytes(row.size_bytes)}`,
    current: open === row.id,
    onPress: () => onOpen(row.id),
    openLabel: `Open dataset ${row.id}`,
  };
}

function List(props: DatasetsViewProps) {
  const { state } = props;
  const now = useNow();
  const { widthClass } = useDevice();
  const screen = { title: "Datasets", large: true, views: true } as const;
  if (state.status === "loading") {
    return (
      <Screen {...screen} subtitle="Loading the datasets">
        <GroupCard>
          <Skeleton label="Loading the datasets" shape="grouped" rows={8} slow={state.slow} />
        </GroupCard>
      </Screen>
    );
  }
  if (!state.data) {
    return (
      <Screen {...screen}>
        <Notice tone="danger" title="The datasets did not load" action={{ label: "Try again", onPress: props.onRetry }}>
          <ErrorText error={state.error} />
        </Notice>
      </Screen>
    );
  }
  const aside = state.stale && !state.error ? <Spinner label="Updating the datasets" /> : undefined;
  const items = state.data.items;
  const bytes = items.reduce((sum, row) => sum + row.size_bytes, 0);
  const open = widthClass === "tablet" ? props.open : null;
  return (
    <Screen {...screen} subtitle={`${plural(items.length, "dataset")}, ${formatBytes(bytes)} on disk. Updated ${formatAgo(state.fetched_at, now)}.`} aside={aside}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="The datasets could not be refreshed" action={{ label: "Try again", onPress: props.onRetry }}>
          {`${state.error.message} Showing the list from ${formatAgo(state.fetched_at, now)}.`}
        </Notice>
      ) : null}
      <OnPcNote>Downloading, updating and deleting data, and SQL queries are on the PC.</OnPcNote>
      {state.status === "empty" || items.length === 0 ? (
        <EmptyState icon="database" title="No datasets on the PC">
          <Text tone="muted">Download data on the PC. It appears here when it is saved.</Text>
        </EmptyState>
      ) : (
        bySource(items).map((group) => (
          <Section key={group.source} label={group.source}>
            <GroupList label={`${group.source} datasets`} rows={group.items.map((row) => appRow(row, open, props.onOpen))} />
          </Section>
        ))
      )}
    </Screen>
  );
}

export function DatasetsView(props: DatasetsViewProps) {
  const { widthClass } = useDevice();
  const list = <List {...props} />;
  if (widthClass === "tablet") {
    return (
      <ListDetail
        widthClass={widthClass}
        list={list}
        detail={props.detail ? <PaneProvider focused={false}>{props.detail}</PaneProvider> : undefined}
        placeholder={
          <PaneProvider focused={false}>
            <EmptyState icon="database" title="Pick a dataset" headingLevel={2}>
              <Text tone="muted">Its rows, a chart of a symbol and its statistics show here.</Text>
            </EmptyState>
          </PaneProvider>
        }
      />
    );
  }
  return list;
}
