import type { ReactNode } from "react";
import type { ScreenState } from "../../design/contract/common";
import { Card, Notice, Skeleton, type SkeletonProps } from "../../design/primitives";
import { errorText } from "../overview/HaltSheet";

// One block of Account detail. Each block loads and fails on its own (Spec 16 section 18.19): while it
// loads it shows its own skeleton, when it fails it shows its own error with Try again, and the other
// blocks keep their data.

export interface BlockProps<T> {
  title: string;
  /** The block in a sentence: "the fills". It names the skeleton and the error. */
  noun: string;
  state: ScreenState<T>;
  shape: SkeletonProps["shape"];
  rows?: number | undefined;
  onRetry: () => void;
  /** Shown at the end of the heading once the data is there: a count, a time. */
  actions?: ((data: T) => ReactNode) | undefined;
  children: (data: T) => ReactNode;
}

export function Block<T>({ title, noun, state, shape, rows, onRetry, actions, children }: BlockProps<T>) {
  const { data } = state;
  if (state.status === "loading" || (data === null && state.status !== "error")) {
    return (
      <Card title={title}>
        <Skeleton label={`Loading ${noun}`} shape={shape} rows={rows} slow={state.slow} />
      </Card>
    );
  }
  if (data === null) {
    return (
      <Card title={title}>
        <Notice tone="danger" title={`${noun.charAt(0).toUpperCase()}${noun.slice(1)} did not load`} action={{ label: "Try again", onPress: onRetry }}>
          {state.error ? errorText(state.error) : "The PC did not answer."}
        </Notice>
      </Card>
    );
  }
  return (
    <Card title={title} actions={actions?.(data)}>
      {state.stale && state.error ? (
        <Notice tone="warning" title={`${noun.charAt(0).toUpperCase()}${noun.slice(1)} could not be refreshed`} action={{ label: "Try again", onPress: onRetry }}>
          {errorText(state.error)}
        </Notice>
      ) : null}
      {children(data)}
    </Card>
  );
}
