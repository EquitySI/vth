import type { ReactNode } from "react";
import { ActionBar, Button, Card, Notice, ProgressBar, Stack, Text } from "../../design/primitives";
import { plural } from "../shared/format";
import type { BuilderModel, JobStep } from "./model";

// The pieces every step has: the bar with the step's action, the running job, a refusal and a failed job.

const WHAT: Record<JobStep, string> = { correlation: "The correlation check", fit: "The fit" };

/** The step's action, kept in view: what is chosen at the start, the buttons at the end. */
export function StepBar({ label, note, children }: { label: string; note: ReactNode; children: ReactNode }) {
  return (
    <ActionBar label={label}>
      <Stack direction="row" gap={3} align="center" justify="between" wrap>
        <Stack gap={0}>{note}</Stack>
        <Stack direction="row" gap={2} align="center" wrap>
          {children}
        </Stack>
      </Stack>
    </ActionBar>
  );
}

export function Running({ model, onCancel }: { model: BuilderModel; onCancel: () => void }) {
  const { job, sending } = model;
  if (!job && !sending) {
    return null;
  }
  const label = job?.label ?? `Starting ${sending?.kind === "correlation" ? "the correlation check" : "the fit"}`;
  const percent = job?.percent ?? null;
  return (
    <Card tone="info" padding={3}>
      <Stack gap={2}>
        <Stack direction="row" gap={3} align="center" justify="between" wrap>
          <Stack direction="row" gap={2} align="baseline" wrap>
            <Text weight="medium">{label}</Text>
            <Text variant="number" announce>{percent === null ? "Starting" : `${percent} %`}</Text>
            <Text size="sm" tone="muted">The settings are read-only while it runs.</Text>
          </Stack>
          {job ? <Button label="Cancel" variant="secondary" size="sm" onPress={onCancel} /> : null}
        </Stack>
        <ProgressBar label={label} value={percent === null ? undefined : percent / 100} />
      </Stack>
    </Card>
  );
}

export function Refused({ model, kind, onCandidates }: { model: BuilderModel; kind: JobStep; onCandidates?: (() => void) | undefined }) {
  const refused = model.refused;
  if (!refused || refused.kind !== kind) {
    return null;
  }
  const { problems, error } = refused;
  const candidates = problems.some((problem) => problem.field.startsWith("candidates"));
  return (
    <Notice
      tone="danger"
      title={problems.length > 0 ? `${WHAT[kind]} was refused: ${plural(problems.length, "problem")}` : `${WHAT[kind]} was refused`}
      {...(candidates && onCandidates ? { action: { label: "Change the candidates", onPress: onCandidates } } : {})}
    >
      <Stack gap={1}>
        {problems.length > 0 ? problems.map((problem) => <Text key={`${problem.field} ${problem.message}`}>{problem.message}</Text>) : <Text>{error.message}</Text>}
      </Stack>
    </Notice>
  );
}

export function Failed({ model, kind, onRetry }: { model: BuilderModel; kind: JobStep; onRetry: () => void }) {
  if (model.failed?.kind !== kind) {
    return null;
  }
  return (
    <Notice tone="danger" title={`${WHAT[kind]} did not finish`} action={{ label: "Retry", onPress: onRetry }}>
      {model.failed.error.message}
    </Notice>
  );
}

/** The refusal of a field, to show under it. */
export const problemOf = (model: BuilderModel, field: string) => model.refused?.problems.find((problem) => problem.field === field)?.message;
