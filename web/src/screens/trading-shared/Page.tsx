import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import type { TradingRows } from "../../design/contract/trading";
import { Button, EmptyState, Notice, Screen, Skeleton, Text, useDevice } from "../../design/primitives";
import { formatClock } from "../shared/format";

// The frame of the live trading views: loading, no account yet, a read that failed, and old numbers
// after a refresh that failed. A first read draws the loading parts with their name; a second read keeps the rows.

export interface TradingPageProps {
  title: string;
  state: ScreenState<TradingRows>;
  onRetry: () => void;
  /** Where an account is connected. */
  onAccounts: () => void;
  /** The view's own action, at the end of the title. */
  action?: ReactNode | undefined;
  children: (book: TradingRows) => ReactNode;
}

export function TradingPage({ title, state, onRetry, onAccounts, action, children }: TradingPageProps) {
  const book = state.data;
  // On the phone and tablet the time of the data is the line under the large title; only Live is a tab's own page.
  const app = useDevice().platform === "app";
  if (!book) {
    return (
      <Screen title={title} large views>
        {state.status === "error" ? (
          <Notice tone="danger" title={`${title} did not load`} action={{ label: "Try again", onPress: onRetry }}>
            {state.error?.message ?? "The PC did not answer."}
          </Notice>
        ) : (
          <Skeleton label={`Loading ${title.toLowerCase()}`} shape="table" rows={8} slow={state.slow} />
        )}
      </Screen>
    );
  }
  const at = state.fetched_at ? `${formatClock(state.fetched_at)} UTC` : null;
  return (
    <Screen
      title={title}
      large
      views
      subtitle={app && at ? `Updated ${at}` : undefined}
      aside={
        app ? (
          action
        ) : (
          <>
            {at ? <Text size="sm" tone="muted">{`Updated ${at}`}</Text> : null}
            {action}
          </>
        )
      }
    >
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
