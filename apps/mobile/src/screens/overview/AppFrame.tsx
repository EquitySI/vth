import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import { GroupCard, Notice, Section, Skeleton, Text, type SectionProps } from "../../design/primitives";
import { formatDateTime } from "../shared/format";
import { ErrorNotice } from "./ErrorNotice";

/** A section of the phone and tablet's Home as its own source, as CardFrame is on the PC: its placeholder, its own
 * error with Try again, its empty text, or its data (kept, with a banner, when a refresh failed). */
export function AppFrame<T>({
  title,
  state,
  onRetry,
  link,
  count,
  rows = 3,
  says,
  empty,
  children,
}: {
  title: string;
  state: ScreenState<T>;
  onRetry: () => void;
  link?: SectionProps["link"];
  count?: number | undefined;
  rows?: number | undefined;
  says?: boolean | undefined;
  empty: string;
  children: (data: T) => ReactNode;
}) {
  const section = { label: title };
  if (state.status === "loading") {
    return (
      <Section {...section}>
        <GroupCard>
          <Skeleton label={`Loading ${title.toLowerCase()}`} slow={Boolean(says && state.slow)} shape="grouped" rows={rows} />
        </GroupCard>
      </Section>
    );
  }
  if (state.data === null) {
    return (
      <Section {...section}>
        <ErrorNotice
          title={`${title} did not load`}
          error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={onRetry}
        />
      </Section>
    );
  }
  return (
    <Section {...section} count={count} link={link}>
      {state.stale && state.error ? (
        <Notice tone="warning" title={`${title} could not refresh`} action={{ label: "Try again", onPress: onRetry }}>
          {`${state.error.message} Showing the data from ${formatDateTime(state.fetched_at)} UTC.`}
        </Notice>
      ) : null}
      {state.status === "empty" ? (
        <GroupCard>
          <Text tone="muted">{empty}</Text>
        </GroupCard>
      ) : (
        children(state.data)
      )}
    </Section>
  );
}
