import { useEffect, useState } from "react";
import { Animated, Easing, View } from "react-native";
import type { AvatarArt } from "../contract/agents";
import { borderWidth, radius } from "../tokens/tokens";
import { ArtMark, tintOf } from "./avatarart";
import { mixColors, useColors, useReduceMotion } from "./theme";

// A rounded square picture of an agent: the mark its owner chose on the computer, or one drawn from its name, on one of six
// tints, with a dot for its state. The tints are the chart colours mixed into the card, so they follow the theme.

export type AvatarStatus = "replying" | "off";

export interface AvatarProps {
  name: string;
  size?: 24 | 40 | 72 | undefined;
  status?: AvatarStatus | undefined;
  /** null: the computer sent none, so the mark is drawn from the name. */
  art?: AvatarArt | null | undefined;
}

const SERIES = ["s1", "s2", "s3", "s4", "s5", "s6"] as const;

function StatusDot({ status, size }: { status: AvatarStatus; size: number }) {
  const colors = useColors();
  const still = useReduceMotion() || status !== "replying";
  const [wave] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (still) {
      return undefined;
    }
    const loop = Animated.loop(Animated.timing(wave, { toValue: 1, duration: 1400, easing: Easing.out(Easing.ease), useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [still, wave]);
  const dot = size > 40 ? 12 : 9;
  // Replying is a filled dot that pulses, Off a hollow ring: they differ in shape as well as colour.
  return (
    <View style={{ bottom: -2, height: dot, position: "absolute", right: -2, width: dot }}>
      {still ? null : (
        <Animated.View
          testID="avatar-pulse"
          style={{
            borderColor: colors.status.infoFill,
            borderRadius: radius.pill,
            borderWidth: borderWidth.thin,
            height: dot,
            opacity: wave.interpolate({ inputRange: [0, 1], outputRange: [0.9, 0] }),
            position: "absolute",
            transform: [{ scale: wave.interpolate({ inputRange: [0, 1], outputRange: [0.8, 1.6] }) }],
            width: dot,
          }}
        />
      )}
      <View
        testID={`avatar-${status}`}
        style={{
          backgroundColor: status === "replying" ? colors.status.infoFill : colors.app.card,
          borderColor: status === "replying" ? colors.app.card : colors.border.strong,
          borderRadius: radius.pill,
          borderWidth: borderWidth.thin,
          height: dot,
          width: dot,
        }}
      />
    </View>
  );
}

/** Decoration beside the name, which is what is read. */
export function Avatar({ name, size = 40, status, art }: AvatarProps) {
  const colors = useColors();
  const seed = art?.seed || name;
  const series = colors.chart[SERIES[art?.tint ?? tintOf(seed)] ?? "s1"];
  return (
    <View accessible={false} accessibilityElementsHidden importantForAccessibility="no-hide-descendants" style={{ height: size, width: size }}>
      <View
        testID="avatar"
        style={{ alignItems: "center", backgroundColor: mixColors(series, colors.app.card, 20), borderRadius: size / 4, height: size, justifyContent: "center", width: size }}
      >
        <ArtMark style={art?.style ?? 0} seed={seed} ink={mixColors(series, colors.text.default, 70)} size={Math.round(size * 0.72)} />
      </View>
      {status ? <StatusDot status={status} size={size} /> : null}
    </View>
  );
}
