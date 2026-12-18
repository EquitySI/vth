import { useReducer } from "react";
import type { TutorialApi, TutorialLang } from "./content/types";
import { useLang } from "../../design/primitives";
import { useResource } from "../shared/resource";
import { TutorialView } from "./TutorialView";
import { hrefOf, markRead, normalized, type TutorialAddress } from "./tutorial";
import { LESSON_IDS } from "./content";

// The container of the Tutorial: loads the course in the app's language, keeps which lessons are read (saved at every
// change) and turns what the person does into an address. It gets the API and `navigate` as props, so it never imports
// a mock or a router.

export interface TutorialProps {
  api: TutorialApi;
  /** The time of the data, from the clock the app uses. */
  now: () => string;
  address: TutorialAddress;
  /** Go to an address of this app. */
  navigate: (address: string, options?: { replace?: boolean | undefined }) => void;
}

function Course({ api, now, address, navigate, lang }: TutorialProps & { lang: TutorialLang }) {
  const resource = useResource((signal) => api.course(lang, signal), { now });
  const [progress, dispatch] = useReducer(
    (current: ReturnType<typeof api.progress>, action: { id: string; read: boolean }) => markRead(current, LESSON_IDS, action.id, action.read),
    undefined,
    () => normalized(api.progress(), LESSON_IDS),
  );
  return (
    <TutorialView
      state={resource.state}
      address={address}
      progress={progress}
      onAddress={(next, options) => navigate(hrefOf({ ...address, term: "", ...next }), options)}
      onRead={(id, read) => {
        api.save(markRead(progress, LESSON_IDS, id, read));
        dispatch({ id, read });
      }}
      onRetry={resource.retry}
    />
  );
}

export function Tutorial(props: TutorialProps) {
  const { lang } = useLang();
  // Another language is another course: it loads again from the start.
  return <Course key={lang} {...props} lang={lang} />;
}

