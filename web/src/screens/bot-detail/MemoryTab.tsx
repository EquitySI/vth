import type { BotView, MemoryText } from "../../design/contract/bots";
import { MEMORY_LIMIT_BYTES } from "../../design/contract/bots";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Button, Code, Columns, Notice, ProgressBar, RowList, Skeleton, Stack, Text, type RowItem } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatCount } from "../shared/format";
import { agoText } from "../chat/format";
import { PAGE, type BotDetailUi } from "./botDetail";
import { bytesText, memoryUsage } from "./format";

// The memory of a bot (Spec 31 section 2.8): MEMORY.md, the index, and the notes beside it, with how full the 1 MiB
// is. Pick a file to read it; the bot writes them, the settings popup edits MEMORY.md.

export interface MemoryTabProps {
  bot: BotView;
  ui: BotDetailUi;
  /** The text of the open file; a file other than the open one is still loading. */
  text: ScreenState<MemoryText | null>;
  /** The file that is open: the one picked, or the first. */
  open: string | null;
  onOpen: (file: string) => void;
  onMore: () => void;
  onRetry: () => void;
}

function Reader({ text, open, onRetry }: Pick<MemoryTabProps, "text" | "open" | "onRetry">) {
  const now = useNow();
  if (open === null) {
    return <Text tone="muted">This agent has no memory files yet.</Text>;
  }
  const data = text.data;
  if (text.error && (data === null || data.file !== open)) {
    return (
      <Notice tone="danger" title={`${open} did not load`} action={{ label: "Try again", onPress: onRetry }}>
        {text.error.message}
      </Notice>
    );
  }
  if (data === null || data.file !== open) {
    return <Skeleton label={`Loading ${open}`} slow={text.slow} shape="text" rows={6} />;
  }
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">{`${bytesText(data.bytes)} · updated ${agoText(data.updated_at, now)}`}</Text>
      <Code label={data.file}>{data.text}</Code>
    </Stack>
  );
}

export function MemoryTab(props: MemoryTabProps) {
  const { bot, ui, open, onOpen, onMore } = props;
  const now = useNow();
  const usage = memoryUsage(bot.stats.memory_bytes);
  const files = bot.memory;
  const shown = files.slice(0, ui.limits.memory);
  const more = files.length - shown.length;
  const rows: RowItem[] = shown.map((file) => ({
    id: file.name,
    primary: (
      <Text variant="mono" weight="medium">
        {file.name}
      </Text>
    ),
    secondary: `${bytesText(file.bytes)} · ${agoText(file.updated_at, now)}`,
    trailing: file.name === open ? <Badge label="Open" tone="info" /> : file.name === "MEMORY.md" ? <Badge label="Index" quiet /> : null,
    onPress: () => onOpen(file.name),
    openLabel: "Read this file",
  }));
  return (
    <Stack gap={4}>
      <Stack gap={1}>
        <ProgressBar label="Memory used" value={usage.value} tone={usage.tone} />
        <Text size="sm" tone="muted">{`${usage.text} across ${formatCount(files.length)} ${files.length === 1 ? "file" : "files"}`}</Text>
      </Stack>
      {bot.stats.over_limit ? (
        <Notice tone="warning" title="Memory is over its limit">
          {`The agent holds ${bytesText(bot.stats.memory_bytes)}; the most is ${bytesText(MEMORY_LIMIT_BYTES)}. It cannot add notes until its memory is trimmed: ask it to merge or delete old notes.`}
        </Notice>
      ) : null}
      <Columns
        ratio="1:2"
        main={
          <Stack gap={3}>
            <RowList label="Memory files" items={rows} />
            {more > 0 ? (
              <Stack gap={2} align="start">
                <Text size="sm" tone="muted">{`Showing ${formatCount(shown.length)} of ${formatCount(files.length)} files`}</Text>
                <Button variant="secondary" label={`Show ${Math.min(PAGE, more)} more`} onPress={onMore} />
              </Stack>
            ) : null}
          </Stack>
        }
        side={<Reader text={props.text} open={open} onRetry={props.onRetry} />}
      />
    </Stack>
  );
}
