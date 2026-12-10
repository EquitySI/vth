import { Pressable } from "react-native";
import { target } from "../tokens/tokens";
import { Track } from "./controls";
import { usePending } from "./pending";

// A switch in a table row: the column says what it turns on, so it draws no label of its own. The name is
// read, and the pressable around the track gives it a 44-point target of its own.

export function RowSwitch({
  label,
  checked,
  onChange,
  disabled,
}: {
  label: string;
  checked: boolean;
  /** A promise it returns shows the switch working until it settles, and it takes no second press. */
  onChange: (checked: boolean) => unknown;
  disabled?: boolean | undefined;
}) {
  const [pending, track] = usePending();
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityState={{ checked, disabled: Boolean(disabled), busy: pending }}
      disabled={disabled}
      onPress={() => {
        if (!pending) {
          track(onChange(!checked));
        }
      }}
      style={{ alignItems: "center", justifyContent: "center", minHeight: target.touch, minWidth: target.touch }}
    >
      <Track checked={checked} disabled={disabled} busy={pending} />
    </Pressable>
  );
}
