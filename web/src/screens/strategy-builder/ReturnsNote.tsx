import { Text } from "../../design/primitives";
import { RETURNS_LABEL } from "../strategy-shared/words";

export { RETURNS_LABEL };

export function ReturnsNote() {
  return (
    <Text size="sm" tone="muted" weight="medium">
      {RETURNS_LABEL}
    </Text>
  );
}
