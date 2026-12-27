import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Animated, Easing, Modal, Platform, View, type ViewProps } from "react-native";
import { duration } from "../tokens/tokens";
import { useReduceMotion, useScreenReader } from "./theme";

// The native window of every sheet, question and popup of the app. No other file draws a `Modal`.
//
// On iOS a window that is taken away while it still slides in can stay over the page, unseen, and no tap reaches the app until
// a new start. A person is too slow for that, an answer of the computer is not. So the steps of one task stand in one window:
// a sheet changes what it holds (`BottomSheet`'s `step`), and where a question takes the place of a sheet, `OneWindow` holds both.
//
// A page can also go while its sheet still slides in: the computer ended the pairing, or another one was chosen. So on iOS the
// window itself opens and closes at once, and the app slides what stands in it (`WindowPanel`). Android keeps its own motion.

export interface AppWindowProps {
  testID?: string | undefined;
  motion: "slide" | "fade";
  /** The back button; left out while it must stay. */
  onRequestClose: (() => void) | undefined;
  /** It turns with the device. */
  turns?: boolean | undefined;
  children: ReactNode;
}

/** The window that is there already: what stands in it says here what the back button does. */
const HeldContext = createContext<RefObject<(() => void) | undefined> | null>(null);

/** How far the panel is on its way in, 0 to 1; null where the system moves the window. */
const EntryContext = createContext<{ motion: "slide" | "fade"; at: Animated.Value } | null>(null);

/** A view that is not there at all takes no tap. */
const FAINT = 0.1;

const ALL_WAYS = ["portrait", "portrait-upside-down", "landscape"] as const;

export function AppWindow(props: AppWindowProps) {
  const held = useContext(HeldContext);
  return held ? <Held {...props} backRef={held} /> : <Own {...props} />;
}

function Own({ testID, motion, onRequestClose, turns = false, children }: AppWindowProps) {
  const ours = Platform.OS === "ios";
  const still = useStill();
  const [at] = useState(() => new Animated.Value(still ? 1 : 0));
  useEffect(() => {
    if (!ours || still) {
      at.setValue(1);
      return;
    }
    // Not with the native driver: a button is measured where React last put it, so a tap while the panel moves would miss it.
    const enter = Animated.timing(at, { toValue: 1, duration: motion === "slide" ? duration.slow : duration.normal, easing: Easing.out(Easing.cubic), useNativeDriver: false });
    enter.start();
    return () => enter.stop();
    // The window enters once; it may be held while the way it would enter changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [at, ours, still]);
  const entry = useMemo(() => (ours ? { motion, at } : null), [ours, motion, at]);
  return (
    <Modal testID={testID} transparent animationType={ours ? "none" : motion} onRequestClose={onRequestClose} statusBarTranslucent supportedOrientations={turns ? [...ALL_WAYS] : undefined}>
      <EntryContext.Provider value={entry}>{children}</EntryContext.Provider>
    </Modal>
  );
}

/** Nothing slides: the person asked for less motion, or a screen reader looks for the sheet at its place. The root asks it as
 * well, so the first sheet knows it from its first frame. */
export function useStill(): boolean {
  const reduce = useReduceMotion();
  const reader = useScreenReader();
  return reduce || reader;
}

/** The sheet or the card in a window: what moves. The shade around it is there at once, and every button works from the first
 * frame. */
export function WindowPanel({ style, ...props }: ViewProps) {
  const entry = useContext(EntryContext);
  if (!entry) {
    return <View {...props} style={style} />;
  }
  const { motion, at } = entry;
  const moved =
    motion === "slide"
      ? { transform: [{ translateY: at.interpolate({ inputRange: [0, 1], outputRange: ["100%", "0%"] }) }] }
      : { opacity: at.interpolate({ inputRange: [0, 1], outputRange: [FAINT, 1] }) };
  return <Animated.View {...props} style={[style, moved]} />;
}

/** Without a window of its own. A picker inside it opens one again. */
function Held({ testID, onRequestClose, backRef, children }: AppWindowProps & { backRef: RefObject<(() => void) | undefined> }) {
  useEffect(() => {
    backRef.current = onRequestClose;
  }, [backRef, onRequestClose]);
  return (
    <HeldContext.Provider value={null}>
      <View testID={testID} style={{ flex: 1 }}>
        {children}
      </View>
    </HeldContext.Provider>
  );
}

/** One window for a sheet and the question that takes its place: hold either of them in it, one at a time. */
export function OneWindow({ children }: { children: ReactNode }) {
  const back = useRef<(() => void) | undefined>(undefined);
  return (
    <Own testID="one-window" motion="slide" onRequestClose={() => back.current?.()} turns>
      <HeldContext.Provider value={back}>{children}</HeldContext.Provider>
    </Own>
  );
}
