import type { FitWarning } from "../../design/contract/strategies";
import { Badge, Stack, Text } from "../../design/primitives";
import { bySeverity, severityTone, severityWord } from "./words";

/** The warnings of a fit, the warnings before the notes, each with its severity in words. */
export function WarningList({ warnings }: { warnings: readonly FitWarning[] }) {
  if (warnings.length === 0) {
    return <Text tone="muted">No warnings.</Text>;
  }
  return (
    <Stack gap={2}>
      {bySeverity(warnings).map((warning) => (
        <Stack key={warning.code} direction="row" gap={2} align="start">
          <Badge label={severityWord(warning.severity)} tone={severityTone(warning.severity)} />
          <Text>{warning.message}</Text>
        </Stack>
      ))}
    </Stack>
  );
}
