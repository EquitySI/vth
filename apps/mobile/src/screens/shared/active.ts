import { useContext, useEffect, useState } from "react";
import { AppState } from "react-native";
import { InFrontContext } from "../../design/primitives/window";

/** True while the screen is in front and the app is in the foreground, from the first render on: so a page knows whether it was
 * built in front of the person. A screen reads again only then (Spec 30 section 6.8): nothing runs in the background, and
 * what stops starts again when the person comes back. */
export function useActive(): boolean {
  const inFront = useContext(InFrontContext);
  // iOS calls an app that starts "inactive" for a moment, with the person before it: that is no way back.
  const [appActive, setAppActive] = useState(AppState.currentState !== "background");
  useEffect(() => {
    const subscription = AppState.addEventListener("change", (next) => setAppActive(next === "active"));
    return () => subscription.remove();
  }, []);
  return inFront && appActive;
}
