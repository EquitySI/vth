import { Text } from "../../design/primitives";
import { RETURNS_LABEL } from "../strategy-shared/words";

export { RETURNS_LABEL };

/** The label once the returns are combined: there are weights then, and still no profile. */
export const COMBINED_LABEL = "No profile. Research only. Cannot run on an account.";

export function ReturnsNote({ combined = false }: { combined?: boolean | undefined }) {
  return (
    <Text size="sm" tone="muted" weight="medium">
      {combined ? COMBINED_LABEL : RETURNS_LABEL}
    </Text>
  );
}
