import { useEffect, useState } from "react";
import { Animated, Easing, View } from "react-native";
import { radius } from "../tokens/tokens";
import { useReduceMotion } from "./theme";

/** A ring with a gap that turns: the drawing of every spinner. While the system asks for less motion it stands
 * still. */
export function SpinnerRing({ size, color, thickness = 2 }: { size: number; color: string; thickness?: number }) {
  const reduce = useReduceMotion();
  const [turn] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (reduce) {
      return undefined;
    }
    const loop = Animated.loop(Animated.timing(turn, { toValue: 1, duration: 800, easing: Easing.linear, useNativeDriver: true }));
    loop.start();
    return () => loop.stop();
  }, [reduce, turn]);
  return (
    <View accessible={false} importantForAccessibility="no-hide-descendants" style={{ height: size, width: size }}>
      <Animated.View
        testID="spinner-ring"
        style={{
          borderColor: color,
          borderRadius: radius.pill,
          borderTopColor: "transparent",
          borderWidth: thickness,
          height: size,
          transform: [{ rotate: turn.interpolate({ inputRange: [0, 1], outputRange: ["0deg", "360deg"] }) }],
          width: size,
        }}
      />
    </View>
  );
}
