import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import { Button, EmptyState, Notice, Screen, Skeleton, Text, useDevice } from "../../design/primitives";
import { formatClock } from "../shared/format";
import type { LogBook } from "./useLogs";

// The frame of the Logs view, as `TradingPage` frames the other live trading views (that one is typed on the book of
// Live, Orders and Positions): loading, no account yet, a read that failed, and old rows after a refresh that failed.
// A first read draws the loading parts with their name; a second read keeps the rows.

export interface LogsPageProps {
  state: ScreenState<LogBook>;
  onRetry: () => void;
  /** Where an account is connected. */
  onAccounts: () => void;
  children: (book: LogBook) => ReactNode;
}

export function LogsPage({ state, onRetry, onAccounts, children }: LogsPageProps) {
  const book = state.data;
  const app = useDevice().platform === "app";
  if (!book) {
    return (
      <Screen title="Logs" large views>
        {state.status === "error" ? (
          <Notice tone="danger" title="Logs did not load" action={{ label: "Try again", onPress: onRetry }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Skeleton label="Loading logs" shape="table" rows={8} slow={state.slow} />
        )}
      </Screen>
    );
  }
  const at = state.fetched_at ? `${formatClock(state.fetched_at)} UTC` : null;
  return (
    <Screen title="Logs" large views subtitle={app && at ? `Updated ${at}` : undefined} aside={app ? undefined : at ? <Text size="sm" tone="muted">{`Updated ${at}`}</Text> : undefined}>
      {state.stale && state.error ? (
        <Notice tone="warning" title="Could not refresh. These are old numbers." action={{ label: "Try again", onPress: onRetry }}>
          {state.error.message}
        </Notice>
      ) : null}
      {book.accounts.length === 0 ? (
        <EmptyState icon="plug" title="No account yet">
          <Text tone="muted">Connect a broker or an exchange first.</Text>
          <Button variant="link" label="Open Accounts" onPress={onAccounts} />
        </EmptyState>
      ) : (
        children(book)
      )}
    </Screen>
  );
}
