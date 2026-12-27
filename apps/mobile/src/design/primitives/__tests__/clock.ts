import { Animated } from "react-native";
import { fireEvent, screen } from "@testing-library/react-native";
import { noop } from "./harness";

// A finger and a moving panel on the clock of a test, for the rules about when a tap counts (HALT-R5).

/** The panel of a window of iOS moves on the clock of the test. What the system moves stays as it is. */
export function onTheClock() {
  const real = Animated.timing;
  jest.spyOn(Animated, "timing").mockImplementation((value, config) => {
    if (config.useNativeDriver) {
      return real(value, config);
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    return {
      start: (done?: (end: { finished: boolean }) => void) => {
        timer = setTimeout(() => {
          (value as Animated.Value).setValue(config.toValue as number);
          done?.({ finished: true });
        }, config.duration);
      },
      stop: () => clearTimeout(timer),
      reset: noop,
    } as unknown as Animated.CompositeAnimation;
  });
}

export const touch = { nativeEvent: { touches: [], pageX: 1, pageY: 1, locationX: 1, locationY: 1, timestamp: 0 }, persist: noop, currentTarget: { measure: noop } };

type Node = ReturnType<typeof screen.getByRole>;

/** Whether a finger gets through to it: what stands around it may take the touch itself. */
function reaches(node: Node): boolean {
  for (let at: Node | null = node.parent as Node | null; at; at = at.parent as Node | null) {
    if (["box-only", "none"].includes(String(at.props.pointerEvents))) {
      return false;
    }
  }
  return true;
}

/** A finger comes down on it now; what it did is told when the finger goes up. */
export async function fingerOn(node: Node) {
  const got = reaches(node);
  if (got) {
    await fireEvent(node, "responderGrant", touch);
  }
  return { up: async () => void (got && (await fireEvent(node, "responderRelease", touch))) };
}
