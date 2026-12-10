import type { ProfileProblem } from "../../design/contract/profiles";
import { KeyValue, Stack, Text } from "../../design/primitives";

/** The problems of a profile file, one line each: the field, then what is wrong with it. */
export function ProblemList({ problems, label }: { problems: readonly ProfileProblem[]; label: string }) {
  return (
    <Stack gap={2}>
      <Text size="sm" tone="muted">{label}</Text>
      <KeyValue columns={1} items={problems.map((problem) => ({ label: problem.field, value: problem.message }))} />
    </Stack>
  );
}
