import type { BotProfile, ProfileFileName } from "../../design/contract/bots";
import { Badge, Button, Code, Heading, Notice, Skeleton, Stack, Text } from "../../design/primitives";
import type { ScreenState } from "../../design/contract/common";
import { FILE_LIMITS, limitText } from "./format";

// The profile of a bot, read on the PC: the instructions it is given (AGENTS.md) and its soul (SOUL.md). Editing is
// the settings popup's job; MEMORY.md has the Memory tab.

export interface ProfileTabProps {
  profile: ScreenState<BotProfile | null>;
  onRetry: () => void;
  onEdit: (file: ProfileFileName) => void;
}

const FILES: { name: ProfileFileName; about: string }[] = [
  { name: "AGENTS.md", about: "What the agent is for and the rules it follows. The platform adds its own text below this." },
  { name: "SOUL.md", about: "How the agent sounds: its manner, not its tasks." },
];

export function ProfileTab({ profile, onRetry, onEdit }: ProfileTabProps) {
  if (profile.status === "loading") {
    return <Skeleton label="Loading the profile" slow={profile.slow} shape="text" rows={6} />;
  }
  const data = profile.data;
  if (data === null) {
    return (
      <Notice tone="danger" title="The profile did not load" action={{ label: "Try again", onPress: onRetry }}>
        {profile.error?.message ?? "The PC did not answer."}
      </Notice>
    );
  }
  return (
    <Stack gap={5}>
      {FILES.map(({ name, about }) => {
        const file = data.files[name];
        return (
          <Stack key={name} gap={2}>
            <Stack direction="row" gap={2} align="center" wrap>
              <Heading level={2}>{name}</Heading>
              {file.default ? <Badge label="Default text" quiet /> : null}
              <Text size="sm" tone="muted">{limitText(file.bytes, FILE_LIMITS[name])}</Text>
              <Button size="sm" variant="secondary" icon="edit" label="Edit" context={name} onPress={() => onEdit(name)} />
            </Stack>
            <Text size="sm" tone="muted">
              {about}
            </Text>
            <Code label={name}>{file.text}</Code>
          </Stack>
        );
      })}
    </Stack>
  );
}
