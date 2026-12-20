import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import { Badge, Card, Notice, Skeleton, type SkeletonProps } from "../../design/primitives";
import { formatDateTime } from "../shared/format";
import { ErrorNotice } from "./ErrorNotice";

export interface CardFrameProps<T> {
  title: string;
  state: ScreenState<T>;
  onRetry: () => void;
  /** The card changed while the screen was open: an Updated badge before its controls. */
  updated?: boolean | undefined;
  /** Controls at the end of the heading. */
  actions?: ReactNode | undefined;
  skeleton?: Pick<SkeletonProps, "shape" | "rows"> | undefined;
  /** Say "Still working..." under the placeholders (only on the first card, so it is said once). */
  says?: boolean | undefined;
  /** What an empty card says, with its next action. */
  empty?: ReactNode | undefined;
  tone?: "default" | "danger" | "warning" | undefined;
  /** Fill the height of the row, so cards side by side end at the same line. */
  fill?: boolean | undefined;
  children: (data: T) => ReactNode;
}

/** One card of the Overview as its own source: its placeholder while it loads, its own error with Try
 * again, its empty text, or its data (kept, with a banner, when a refresh failed). */
export function CardFrame<T>({ title, state, onRetry, updated = false, actions, skeleton, says, empty, tone = "default", fill = false, children }: CardFrameProps<T>) {
  if (state.status === "loading") {
    return (
      <Card title={title} fill={fill}>
        <Skeleton label={`Loading ${title.toLowerCase()}`} shape={skeleton?.shape ?? "rows"} rows={skeleton?.rows ?? 3} slow={Boolean(says && state.slow)} />
      </Card>
    );
  }
  if (state.data === null) {
    return (
      <Card title={title} fill={fill}>
        <ErrorNotice
          title={`${title} did not load`}
          error={state.error ?? { code: "NETWORK", message: "The server did not answer.", problems: [], retryable: true, command: null }}
          onRetry={onRetry}
        />
      </Card>
    );
  }
  return (
    <Card
      title={title}
      actions={
        updated ? (
          <>
            <Badge label="Updated" tone="info" icon="refresh" />
            {actions}
          </>
        ) : (
          actions
        )
      }
      tone={tone}
      fill={fill}
    >
      {state.stale && state.error ? (
        <Notice tone="warning" title={`${title} could not refresh`} action={{ label: "Try again", onPress: onRetry }}>
          {`${state.error.message} Showing the data from ${formatDateTime(state.fetched_at)} UTC.`}
        </Notice>
      ) : null}
      {state.status === "empty" && empty ? empty : children(state.data)}
    </Card>
  );
}
