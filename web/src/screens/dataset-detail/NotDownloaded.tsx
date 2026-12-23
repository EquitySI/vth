import type { DatasetRow } from "../../design/contract/datasets";
import { Button, EmptyState, Notice, ProgressBar, Screen, Stack, Text, useDevice } from "../../design/primitives";
import { SYMBOL_LIST_PAGE } from "../datasets/entries";
import { datasetTitle } from "../datasets/format";
import { plural } from "../shared/format";

// A dataset that holds no data yet: "Not downloaded yet" with Download, which opens the form, the way to its
// symbol list, and no views.

export interface NotDownloadedProps {
  row: DatasetRow;
  onList: () => void;
  onDownload: () => void;
  onSymbolList: (market: string) => void;
  onCancel: () => unknown;
}

export function NotDownloaded({ row, onList, onDownload, onSymbolList, onCancel }: NotDownloadedProps) {
  const { platform } = useDevice();
  const pc = platform === "pc";
  const { job, market_id: market } = row;
  return (
    <Screen title={row.id} large back={{ label: "Datasets", onPress: onList }} subtitle={`${datasetTitle(row)} · ${plural(row.listed.length, "symbol")} listed`}>
      {job ? (
        <Stack gap={2} align="start">
          <Text weight="medium">{`Downloading ${job.percent} %: ${job.label}. It runs as a job: you can leave this page.`}</Text>
          <ProgressBar label={`Download of ${row.id}`} value={job.percent / 100} />
          {pc ? <Button variant="secondary" icon="close" label="Cancel" context="the download" onPress={onCancel} /> : null}
        </Stack>
      ) : (
        <>
          {row.error ? (
            <Notice tone="danger" title="The download failed">
              {row.error}
            </Notice>
          ) : null}
          <EmptyState
            icon="database"
            title="Not downloaded yet"
            action={pc ? { label: row.error ? "Download again" : "Download", onPress: onDownload } : undefined}
            secondaryAction={market && SYMBOL_LIST_PAGE ? { label: "Symbol list", onPress: () => onSymbolList(market), variant: "secondary" } : undefined}
          >
            <Text tone="muted">{pc ? "A download fetches the symbols of the list." : "Download it on the PC. Its rows appear here once the PC has it."}</Text>
          </EmptyState>
        </>
      )}
    </Screen>
  );
}
