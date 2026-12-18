import type { ReactNode } from "react";
import { Screen, Stack, Text } from "../../design/primitives";

/** The screen of the Studio, or, in the Code tab of the alpha page, its content under the page's own title. */
export function Frame({ embedded, title, subtitle, aside, children }: { embedded: boolean | undefined; title: string; subtitle?: string; aside?: ReactNode; children: ReactNode }) {
  if (!embedded) {
    return (
      <Screen title={title} subtitle={subtitle} aside={aside}>
        {children}
      </Screen>
    );
  }
  return (
    <Stack gap={3}>
      {subtitle || aside ? (
        <Stack direction="row" gap={2} align="center" wrap>
          {subtitle ? (
            <Text size="sm" tone="muted">
              {subtitle}
            </Text>
          ) : null}
          {aside}
        </Stack>
      ) : null}
      {children}
    </Stack>
  );
}
