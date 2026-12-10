import { useEffect, useState } from "react";
import { Text as NativeText, View } from "react-native";
import { SpinnerRing } from "./spinner";
import { borderWidth, elevation, radius, space } from "../tokens/tokens";
import { size as scale, useColors } from "./theme";
import { useUpdating } from "./updating";

/** How long a read is waited for before it is said: a quick answer shows nothing. */
export const UPDATING_WAIT_MS = 250;

/** A small pill at the top while something is read again: the page keeps what it shows. It appears only after a
 * moment, so a quick answer shows nothing, and it is read out once, politely. */
export function UpdatingMark() {
  const colors = useColors();
  const updating = useUpdating();
  const [waited, setWaited] = useState(false);
  useEffect(() => {
    if (!updating) {
      return undefined;
    }
    const timer = setTimeout(() => setWaited(true), UPDATING_WAIT_MS);
    return () => {
      clearTimeout(timer);
      setWaited(false);
    };
  }, [updating]);
  const shown = updating && waited;
  return (
    <View role="status" aria-live="polite" pointerEvents="none" style={{ alignItems: "center", left: 0, position: "absolute", right: 0, top: space[2], zIndex: 60 }}>
      {shown ? (
        <View
          style={{
            alignItems: "center",
            backgroundColor: colors.bg.raised,
            borderColor: colors.border.default,
            borderRadius: radius.pill,
            borderWidth: borderWidth.thin,
            elevation: 4,
            flexDirection: "row",
            gap: space[2],
            paddingHorizontal: space[3],
            paddingVertical: space[1],
            shadowColor: elevation.scrim,
            shadowOpacity: 0.5,
            shadowRadius: 12,
          }}
        >
          <SpinnerRing size={12} color={colors.text.muted} />
          <NativeText style={{ color: colors.text.muted, fontSize: scale.sm }}>Updating</NativeText>
        </View>
      ) : null}
    </View>
  );
}
