import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode, type RefObject } from "react";
import { Animated, Easing, Modal, Platform, Pressable, View, type ViewProps } from "react-native";
import { duration } from "../tokens/tokens";
import { SECOND_TAP_MS, SHOWN_AT_LATEST_MS, SYSTEM_MOTION_MS, after } from "./moments";
import { useReduceMotion, useScreenReader } from "./theme";

// The native window of every sheet, question and popup of the app. No other file draws a `Modal`.
//
// On iOS a window that is taken away while it still slides in can stay over the page, unseen, and no tap reaches the app until
// a new start. A person is too slow for that, an answer of the computer is not. So the steps of one task stand in one window:
// a sheet changes what it holds (`BottomSheet`'s `step`), and where a question takes the place of a sheet, `OneWindow` holds both.
//
// A page can also go while its sheet still slides in: the computer ended the pairing, or another one was chosen. So on iOS the
// window itself opens and closes at once, and the app slides what stands in it (`WindowPanel`). Android keeps its own motion.
//
// While a panel moves, a button of it passes the places of the others: a tap meant for Cancel once pressed Halt. So what
// stands in a panel takes no tap until the panel stands still, and the button that changes something none in the time of a
// double tap after it came: it can lie under the finger that opened the question (HALT-R5 of `src/logic/logic.json`). The
// shade and the back button close a window as soon as it is open.

// A page stays mounted under the one that opens over it, and a window is over the whole app. So only the page in front shows its
// windows: `InFrontContext`, which the navigator's layout of a page gives. What a page has open is its own to end.

/** The page is the one in front. True for what stands over every page: the shell and its sheets. */
export const InFrontContext = createContext(true);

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

/** The panel is at its place. True where there is no window around. */
const StandsContext = createContext(true);

/** Whether the button of a change takes a tap that begins now; null where nothing waits. */
const ChangeContext = createContext<(() => boolean) | null>(null);

/** A view that is not there at all takes no tap. */
const FAINT = 0.1;

const ALL_WAYS = ["portrait", "portrait-upside-down", "landscape"] as const;

export function AppWindow(props: AppWindowProps) {
  const held = useContext(HeldContext);
  return held ? <Held {...props} backRef={held} /> : <Own {...props} />;
}

function Own(props: AppWindowProps) {
  return useContext(InFrontContext) ? <Native {...props} /> : null;
}

function Native({ testID, motion, onRequestClose, turns = false, children }: AppWindowProps) {
  const ours = Platform.OS === "ios";
  const still = useStill();
  const [at] = useState(() => new Animated.Value(still ? 1 : 0));
  const [came, setCame] = useState(false);
  const stands = came || (ours && still);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (ours) {
      return undefined;
    }
    return after(shown ? SYSTEM_MOTION_MS : SHOWN_AT_LATEST_MS, () => setCame(true));
  }, [ours, shown]);
  useEffect(() => {
    if (!ours) {
      return;
    }
    if (still) {
      at.setValue(1);
      return;
    }
    // Not with the native driver: a button is measured where React last put it, so a tap while the panel moves would miss it.
    const enter = Animated.timing(at, { toValue: 1, duration: motion === "slide" ? duration.slow : duration.normal, easing: Easing.out(Easing.cubic), useNativeDriver: false });
    enter.start(({ finished }) => {
      if (finished) {
        setCame(true);
      }
    });
    return () => enter.stop();
    // The window enters once; it may be held while the way it would enter changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [at, ours, still]);
  const entry = useMemo(() => (ours ? { motion, at } : null), [ours, motion, at]);
  return (
    <Modal testID={testID} transparent animationType={ours ? "none" : motion} onRequestClose={onRequestClose} onShow={() => setShown(true)} statusBarTranslucent supportedOrientations={turns ? [...ALL_WAYS] : undefined}>
      <EntryContext.Provider value={entry}>
        <StandsContext.Provider value={stands}>{children}</StandsContext.Provider>
      </EntryContext.Provider>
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

/** The sheet or the card in a window: what moves. The shade around it is there at once. Until it stands still the panel takes
 * every tap on it itself, so none reaches a button, a row or a field of it, nor what is behind it. */
export function WindowPanel({ style, ...props }: Omit<ViewProps, "pointerEvents">) {
  const entry = useContext(EntryContext);
  const pointerEvents = useContext(StandsContext) ? "auto" : "box-only";
  if (!entry) {
    return <View {...props} pointerEvents={pointerEvents} style={style} />;
  }
  const { motion, at } = entry;
  const moved =
    motion === "slide"
      ? { transform: [{ translateY: at.interpolate({ inputRange: [0, 1], outputRange: ["100%", "0%"] }) }] }
      : { opacity: at.interpolate({ inputRange: [0, 1], outputRange: [FAINT, 1] }) };
  return <Animated.View {...props} pointerEvents={pointerEvents} style={[style, moved]} />;
}

/** Around what a question or a sheet offers: what changes something there (`ChangePressable`) waits until the panel stands still
 * and the time of a double tap is over, counted anew for each `step`. */
export function ChangesWait({ step, children }: { step?: string | undefined; children: ReactNode }) {
  const stands = useContext(StandsContext);
  const still = useRef(false);
  const past = useRef(false);
  useEffect(() => {
    still.current = stands;
  }, [stands]);
  useEffect(() => {
    past.current = false;
    return after(SECOND_TAP_MS, () => {
      past.current = true;
    });
  }, [step]);
  const takes = useCallback(() => still.current && past.current, []);
  return <ChangeContext.Provider value={takes}>{children}</ChangeContext.Provider>;
}

/** What a person presses. Where it `changes` something, a tap counts only when it began after the wait of `ChangesWait`. */
export function ChangePressable({ changes, onPress, ...props }: Omit<ComponentProps<typeof Pressable>, "onPress" | "onPressIn" | "onPressOut"> & { changes: boolean; onPress?: (() => void) | undefined }) {
  const wait = useContext(ChangeContext);
  const takes = changes ? wait : null;
  // Whether it took a tap when the one that is on it began. A screen reader presses without a beginning.
  const began = useRef<boolean | null>(null);
  // The end of a tap comes before its press: a finger that slid off leaves nothing behind for the next press.
  const forget = () => queueMicrotask(() => (began.current = null));
  const press = () => {
    const counts = takes === null || (began.current ?? takes());
    began.current = null;
    if (counts) {
      onPress?.();
    }
  };
  return <Pressable {...props} onPressIn={takes ? () => void (began.current = takes()) : undefined} onPressOut={takes ? forget : undefined} onPress={onPress && press} />;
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
