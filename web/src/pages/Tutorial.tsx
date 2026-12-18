import { useMemo } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { LESSON_IDS, courseOf } from "../screens/tutorial/content";
import type { TutorialApi, TutorialProgress } from "../screens/tutorial/content/types";
import { Tutorial as TutorialScreen } from "../screens/tutorial/Tutorial";
import { addressOf, normalized } from "../screens/tutorial/tutorial";

/** Where the lessons a person marked as read are kept: this device, like the workspace session (Spec 16 section 14.7). */
export const TUTORIAL_KEY = "vt-tutorial";

/** The lessons read on this device. A browser that refuses its storage, or text that is not a list of lessons (the
 * five steps the page had before), reads as nothing read. */
export function readProgress(): TutorialProgress {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(TUTORIAL_KEY) ?? "null");
    const read = stored && typeof stored === "object" ? (stored as { read?: unknown }).read : null;
    return normalized({ read: Array.isArray(read) ? read.filter((id): id is string => typeof id === "string") : [] }, LESSON_IDS);
  } catch {
    return { read: [] };
  }
}

export function writeProgress(progress: TutorialProgress): void {
  try {
    localStorage.setItem(TUTORIAL_KEY, JSON.stringify(normalized(progress, LESSON_IDS)));
  } catch {
    // No storage: what was read lasts until the page closes.
  }
}

/** The lessons are bundled with the app: the course is there at once, and reading it sends no command and no request. */
export const tutorialApi: TutorialApi = {
  progress: readProgress,
  save: writeProgress,
  course: (lang) => Promise.resolve(courseOf(lang)),
};

const now = () => new Date().toISOString();

/** The Tutorial (S-33, `/tutorial?lesson=&term=&q=`): six lessons from the basics to the advanced and a glossary of 66
 * terms, in the app's language. The address is the place: the lesson, the open term and the search. */
export function Tutorial() {
  const navigate = useNavigate();
  const location = useLocation();
  const address = useMemo(() => addressOf(new URLSearchParams(location.search)), [location.search]);
  return <TutorialScreen api={tutorialApi} now={now} address={address} navigate={(to, options) => void navigate(to, options)} />;
}
