import type { ErrorView } from "../../design/contract/common";
import { Notice } from "../../design/primitives";

/** An error of the server as the screen shows it: the message and the problems verbatim, what to do next
 * as the action. A command that cannot be retried has no action. */
export function ErrorNotice({
  title,
  error,
  tone = "danger",
  onRetry,
  retryLabel = "Try again",
}: {
  title: string;
  error: ErrorView;
  tone?: "danger" | "warning";
  onRetry?: (() => void) | undefined;
  retryLabel?: string;
}) {
  // The message and the problems as the server gave them, read as sentences one after the other.
  const sentence = (text: string) => (/[.!?:]$/.test(text) ? text : `${text}.`);
  const lines = error.problems.length === 0 ? [error.message] : [error.message, ...error.problems.map((problem) => problem.message)].map(sentence);
  return (
    <Notice
      tone={tone}
      title={title}
      action={onRetry && error.retryable ? { label: retryLabel, onPress: onRetry } : undefined}
    >
      {lines.join(" ")}
    </Notice>
  );
}
