import type { MemoryFile, MemoryList } from "../../api/types";
import type { ScreenState } from "../../design/contract/common";
import { BottomSheet, GroupCard, GroupList, Notice, ProgressBar, RichText, Section, Skeleton, Stack, Text } from "../../design/primitives";
import { useNow } from "../shared/clock";
import { formatAgo } from "../shared/format";
import { bodyOf, bytesText, isIndex, memoryUsage, noteName } from "./memory";

// What an agent remembers, opened from its settings: how full its memory is and its notes, the index first. A note opens in a
// sheet to be read; the agent writes them, and they are edited on the computer.

export interface AgentMemoryViewProps {
  state: ScreenState<MemoryList>;
  /** The note that is open to be read; null: none. */
  file: string | null;
  text: ScreenState<MemoryFile>;
  onRetry: () => void;
  onFile: (file: string | null) => void;
  onRetryFile: () => void;
}

function Reader({ file, text, onClose, onRetry }: { file: string; text: ScreenState<MemoryFile>; onClose: () => void; onRetry: () => void }) {
  const now = useNow();
  const name = noteName(file);
  const data = text.data?.file === file ? text.data : null;
  return (
    <BottomSheet title={name} subtitle={data ? formatAgo(data.updated_at, now) : undefined} onClose={onClose}>
      {data ? (
        <GroupCard>
          <RichText text={bodyOf(data.text)} />
        </GroupCard>
      ) : text.error ? (
        <Notice tone="danger" title="The note did not load" action={{ label: "Try again", onPress: onRetry }}>
          {text.error.message}
        </Notice>
      ) : (
        <Skeleton label="Loading the note" shape="text" rows={6} slow={text.slow} />
      )}
    </BottomSheet>
  );
}

export function AgentMemoryView({ state, file, text, onRetry, onFile, onRetryFile }: AgentMemoryViewProps) {
  const now = useNow();
  const { data } = state;
  if (state.status === "loading") {
    return (
      <GroupCard>
        <Skeleton label="Loading the memory" rows={5} slow={state.slow} />
      </GroupCard>
    );
  }
  if (data === null) {
    return (
      <Notice tone="danger" title="The memory did not load" action={{ label: "Try again", onPress: onRetry }}>
        {state.error?.message ?? "The computer did not answer."}
      </Notice>
    );
  }
  const usage = memoryUsage(data.total_bytes, data.limit_bytes);
  const notes = [...data.items].sort((a, b) => Number(isIndex(b.file)) - Number(isIndex(a.file)));
  return (
    <Stack gap={4}>
      {data.over_limit ? (
        <Notice tone="warning" title="The memory is over its limit">
          {`The agent holds ${bytesText(data.total_bytes)}; the most is ${bytesText(data.limit_bytes)}. It cannot add notes until it has less: ask it to merge or delete old ones.`}
        </Notice>
      ) : null}
      {notes.length === 0 ? (
        <GroupCard>
          <Text tone="muted">This agent has no notes yet.</Text>
        </GroupCard>
      ) : (
        <>
          <GroupCard>
            <ProgressBar label="Memory used" value={usage.value} tone={usage.tone} />
            <Text size="sm" tone="muted">{usage.text}</Text>
          </GroupCard>
          <Section label="Notes" count={notes.length}>
            <GroupList
              label="Notes"
              rows={notes.map((note) => ({ id: note.file, title: noteName(note.file), second: bytesText(note.bytes), wrap: true, time: formatAgo(note.updated_at, now), onPress: () => onFile(note.file) }))}
            />
          </Section>
        </>
      )}
      {file === null ? null : <Reader file={file} text={text} onClose={() => onFile(null)} onRetry={onRetryFile} />}
    </Stack>
  );
}
