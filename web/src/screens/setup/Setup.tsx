import { useReducer } from "react";
import type { SetupApi, SetupView as SetupData } from "../../design/contract/setup";
import { toErrorView, useResource } from "../shared/resource";
import { SetupView } from "./SetupView";
import { canSave, formOf, isEmptySetup, setupForm } from "./setup";

// S-32: Setup. Reads `app_status`, and on Save and check writes the choice (`app_set_config`) and reads the
// status again, so the answer on screen is what the program says now.

export interface SetupProps {
  api: SetupApi;
  /** The mock clock, as an ISO time. */
  now: () => string;
  /** Leave Setup for the workspace. */
  onOpen: () => void;
}

export function Setup({ api, now, onOpen }: SetupProps) {
  const [form, dispatch] = useReducer(setupForm, null, () => formOf(null));
  const resource = useResource<SetupData>(
    async (signal) => {
      const view = await api.status(signal);
      if (!signal.aborted) {
        dispatch({ type: "loaded", view });
      }
      return view;
    },
    { now, isEmpty: isEmptySetup },
  );
  const { patch } = resource;
  const save = () => {
    if (!canSave(form)) {
      dispatch({ type: "invalid" });
      return;
    }
    dispatch({ type: "saving" });
    api.save({ cli: form.cli, home: form.home }).then(
      (view) => {
        patch(() => view);
        dispatch({ type: "saved", view });
      },
      (error: unknown) => dispatch({ type: "failed", message: toErrorView(error).message }),
    );
  };
  return (
    <SetupView
      state={resource.state}
      form={form}
      onCli={(value) => dispatch({ type: "cli", value })}
      onHome={(value) => dispatch({ type: "home", value })}
      onSave={save}
      onOpen={onOpen}
      onRetry={resource.retry}
    />
  );
}
