import { useReducer } from "react";
import type { TutorialApi } from "../../design/contract/tutorial";
import { TutorialView } from "./TutorialView";
import { normalized, tutorialReducer } from "./tutorial";

// The container of S-33: reads what the person ticked, saves it at every change, and opens a step's screen.
// It gets the API and `navigate` as props, so it never imports a mock or a router.

export interface TutorialProps {
  api: TutorialApi;
  /** Open this address: "/research/datasets/download". */
  navigate: (address: string) => void;
}

export function Tutorial({ api, navigate }: TutorialProps) {
  const [progress, dispatch] = useReducer(tutorialReducer, undefined, () => normalized(api.progress()));
  const change = (action: Parameters<typeof tutorialReducer>[1]) => {
    api.save(tutorialReducer(progress, action));
    dispatch(action);
  };
  return (
    <TutorialView
      progress={progress}
      onOpen={navigate}
      onTick={(id, done) => change({ type: "tick", id, done })}
      onReset={() => change({ type: "reset" })}
    />
  );
}
