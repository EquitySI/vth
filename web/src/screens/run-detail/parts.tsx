import type { ReactNode } from "react";
import { Card, Heading, Stack, Text } from "../../design/primitives";

// Small pieces both the single run and the book run use.

export function SectionTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Heading level={2}>{title}</Heading>
      {children}
    </Stack>
  );
}

export function AssumptionsCard({ lines }: { lines: readonly string[] }) {
  return (
    <Card title="Assumptions">
      <Stack gap={2}>
        {lines.map((line) => (
          <Text key={line} tone="muted">{line}</Text>
        ))}
      </Stack>
    </Card>
  );
}
