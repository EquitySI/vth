// The moments a window waits for before what stands in it takes a tap (`window.tsx`). A test has none of them, as it has no
// motion (setup-jest.js), unless it is about them.

/** The second tap of a double tap comes within this time of the first: Android counts 300 ms, iOS up to 500. */
export const SECOND_TAP_MS = 500;

/** Android moves a window itself, for 200 ms (`config_shortAnimTime`), and does not tell when it stands. With room for a slow
 * device. */
export const SYSTEM_MOTION_MS = 300;

/** A window that did not say that it is shown is taken for shown after this. */
export const SHOWN_AT_LATEST_MS = 1_000;

/** Does it after that time; what comes back calls it off. */
export function after(ms: number, done: () => void): () => void {
  const timer = setTimeout(done, ms);
  return () => clearTimeout(timer);
}
