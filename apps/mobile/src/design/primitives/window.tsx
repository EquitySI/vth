import { createContext, useContext, useEffect, useRef, type ReactNode, type RefObject } from "react";
import { Modal, View } from "react-native";

// The native window of every sheet, question and popup of the app. No other file draws a `Modal`.
//
// On iOS a window that is taken away while it still slides in can stay over the page, unseen, and no tap reaches the app until
// a new start. A person is too slow for that, an answer of the computer is not. So the steps of one task stand in one window:
// a sheet changes what it holds (`BottomSheet`'s `step`), and where a question takes the place of a sheet, `OneWindow` holds both.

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

const ALL_WAYS = ["portrait", "portrait-upside-down", "landscape"] as const;

export function AppWindow(props: AppWindowProps) {
  const held = useContext(HeldContext);
  return held ? <Held {...props} backRef={held} /> : <Own {...props} />;
}

function Own({ testID, motion, onRequestClose, turns = false, children }: AppWindowProps) {
  return (
    <Modal testID={testID} transparent animationType={motion} onRequestClose={onRequestClose} statusBarTranslucent supportedOrientations={turns ? [...ALL_WAYS] : undefined}>
      {children}
    </Modal>
  );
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
