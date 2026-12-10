import type { ReactNode } from "react";
import { Stack, Text } from "../../design/primitives";
import { useI18n } from "../../i18n";

const MAX_NOTES_LINES = 12;

/** One line of update status text. */
export function UpdateLine({ children, tone }: { children: ReactNode; tone?: "muted" | "danger" | undefined }) {
  return (
    <Text size="sm" tone={tone}>
      {children}
    </Text>
  );
}

export function ReleaseNotes({ notes }: { notes: string }) {
  const { t } = useI18n();
  if (!notes.trim()) return null;
  return (
    <Stack gap={1}>
      <UpdateLine tone="muted">{t.updates.releaseNotes}</UpdateLine>
      <Text size="sm" lines={MAX_NOTES_LINES}>
        {notes.trim()}
      </Text>
    </Stack>
  );
}
