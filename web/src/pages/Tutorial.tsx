import { useNavigate } from "react-router-dom";
import type { TutorialApi, TutorialProgress, TutorialStepId } from "../design/contract/tutorial";
import { Tutorial as TutorialScreen } from "../screens/tutorial/Tutorial";
import { ORDER, normalized } from "../screens/tutorial/tutorial";

/** Where the steps a person ticked are kept: this device, like the workspace session (Spec 16 section 14.7). */
export const TUTORIAL_KEY = "vt-tutorial";

/** The ticks from this device. A browser that refuses its storage, or text that is not a list of steps, reads as nothing
 * ticked: the page still shows its five steps. */
export function readProgress(): TutorialProgress {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(TUTORIAL_KEY) ?? "null");
    const done = stored && typeof stored === "object" ? (stored as { done?: unknown }).done : null;
    return normalized({ done: Array.isArray(done) ? done.filter((id): id is TutorialStepId => ORDER.includes(id as TutorialStepId)) : [] });
  } catch {
    return { done: [] };
  }
}

export function writeProgress(progress: TutorialProgress): void {
  try {
    localStorage.setItem(TUTORIAL_KEY, JSON.stringify(normalized(progress)));
  } catch {
    // No storage: the ticks last until the page closes.
  }
}

const api: TutorialApi = { progress: readProgress, save: writeProgress };

/** The Tutorial (S-33, Spec 16 section 18.30, `/tutorial`): five steps from data to paper trading. It is static content
 * that sends no command and has no loading, empty or error part; a button opens the real screen of its step. */
export function Tutorial() {
  const navigate = useNavigate();
  return <TutorialScreen api={api} navigate={(address) => navigate(address)} />;
}
