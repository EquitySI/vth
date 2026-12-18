import type { ReactNode } from "react";
import { Heading, Stack } from "../../design/primitives";

// Small pieces both the single run and the book run use.

export function SectionTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Stack direction="row" gap={2} align="center" wrap>
      <Heading level={2}>{title}</Heading>
      {children}
    </Stack>
  );
}
