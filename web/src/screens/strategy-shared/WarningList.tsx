import type { FitWarning } from "../../design/contract/strategies";
import { Badge, Stack, Text } from "../../design/primitives";
import { WARNING_MEANING, bySeverity, severityTone, severityWord } from "./words";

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
          <Stack gap={1} align="start">
            {WARNING_MEANING[warning.code] ? (
              <Stack direction="row" gap={2} align="center" wrap>
                <Badge label={warning.code} quiet verbatim />
                <Text size="sm" tone="muted">{WARNING_MEANING[warning.code]}</Text>
              </Stack>
            ) : null}
            <Text>{warning.message}</Text>
          </Stack>
        </Stack>
      ))}
    </Stack>
  );
}
