import { Card, Screen, Stack, Text } from "../../design/primitives";

// A stand-in for a screen that is drawn elsewhere: the workspace states only need something in the pane.
export function Stub({ title, note }: { title: string; note: string }) {
  return (
    <Screen title={title}>
      <Card>
        <Stack gap={2}>
          <Text weight="bold">{title}</Text>
          <Text tone="muted">{note}</Text>
        </Stack>
      </Card>
    </Screen>
  );
}
