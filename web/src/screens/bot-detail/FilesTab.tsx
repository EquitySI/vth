import type { BotFileRow, BotFilesView } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, EmptyState, Icon, Notice, ProgressBar, Skeleton, Stack, Table, Text, type Column } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatCount } from "../shared/format";
import { agoText } from "../chat/format";
import { PAGE, crumbsOf, type BotDetailUi } from "./botDetail";
import { bytesText } from "./format";

// The files a bot keeps in its files/ folder (Spec 31 section 2.9), one level at a time, folders first. Read only:
// the bot writes them. The bar shows how much of the folder's limit they use.

export interface FilesTabProps {
  state: ScreenState<BotFilesView | null>;
  ui: BotDetailUi;
  /** The folder the page asks for; a view of another folder is still loading. */
  folder: string;
  onOpenFolder: (path: string) => void;
  onMore: () => void;
  onRetry: () => void;
}

const TYPE_LABEL: Record<BotFileRow["type"], string> = { file: "File", dir: "Folder", symlink: "Link", other: "Other" };

function columns(now: Date, onOpenFolder: (path: string) => void): Column<BotFileRow>[] {
  return [
    {
      key: "name",
      header: "Name",
      primary: true,
      cell: (row) =>
        row.type === "dir" ? (
          <Button variant="link" icon="chevronRight" label={row.name} context="folder" onPress={() => onOpenFolder(row.path)} />
        ) : (
          <Text variant="mono">{row.name}</Text>
        ),
    },
    { key: "type", header: "Type", optional: true, cell: (row) => (row.type === "file" ? <Text tone="muted">{TYPE_LABEL[row.type]}</Text> : <Badge label={TYPE_LABEL[row.type]} quiet />) },
    { key: "size", header: "Size", align: "end", cell: (row) => <Text variant="number">{bytesText(row.bytes)}</Text> },
    { key: "updated", header: "Updated", cell: (row) => <Text variant="number">{agoText(row.updated_at, now)}</Text> },
  ];
}

export function FilesTab({ state, ui, folder, onOpenFolder, onMore, onRetry }: FilesTabProps) {
  const now = useNow();
  const data = state.data;
  const crumbs = crumbsOf(folder);
  const bar = (
    <Stack direction="row" gap={1} align="center" wrap>
      {crumbs.map((crumb, at) => (
        <Stack key={crumb.path} direction="row" gap={1} align="center">
          {at > 0 ? <Icon name="chevronRight" size={14} /> : null}
          {at === crumbs.length - 1 ? (
            <Text weight="medium" variant="mono">
              {crumb.name}
            </Text>
          ) : (
            <Button size="sm" variant="link" label={crumb.name} context="folder" onPress={() => onOpenFolder(crumb.path)} />
          )}
        </Stack>
      ))}
    </Stack>
  );
  if (state.error && (data === null || data.path !== folder)) {
    return (
      <Stack gap={3}>
        {bar}
        <Notice tone="danger" title="The folder did not load" action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      </Stack>
    );
  }
  if (data === null || data.path !== folder) {
    return (
      <Stack gap={3}>
        {bar}
        <Skeleton label="Loading the files" shape="table" rows={5} slow={state.slow} />
      </Stack>
    );
  }
  const shown = data.items.slice(0, ui.limits.files);
  const more = data.items.length - shown.length;
  const share = Math.min(1, data.total_bytes / data.limit_bytes);
  return (
    <Stack gap={3}>
      {bar}
      {data.items.length === 0 ? (
        <EmptyState icon="file" title="This folder is empty" headingLevel={2}>
          The agent puts files it makes here.
        </EmptyState>
      ) : (
        <Stack gap={3}>
          <Table label="Files" columns={columns(now, onOpenFolder)} rows={shown} rowKey={(row) => row.path} dense />
          {more > 0 ? (
            <Stack gap={2} align="start">
              <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(data.items.length)} items`}</Text>
              <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={onMore} />
            </Stack>
          ) : null}
        </Stack>
      )}
      <Stack gap={1}>
        <ProgressBar label="Files used" value={share} tone={share >= 0.8 ? "warning" : "accent"} />
        <Text size="sm" tone="muted">{`${bytesText(data.total_bytes)} of ${bytesText(data.limit_bytes)} used by every file the agent keeps`}</Text>
      </Stack>
    </Stack>
  );
}
