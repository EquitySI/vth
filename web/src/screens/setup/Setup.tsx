import { useReducer, type ReactNode } from "react";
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
  /** What the app shows under the choice, besides the choice: the update check. */
  extra?: ReactNode;
  /** After a save the app reads the status again: the other screens read theirs again too. */
  onSaved?: (() => void) | undefined;
}

export function Setup({ api, now, onOpen, extra, onSaved }: SetupProps) {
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
        onSaved?.();
      },
      (error: unknown) => dispatch({ type: "failed", message: toErrorView(error).message }),
    );
  };
  // A cancelled dialog changes nothing; a failed one says so in the form.
  const browse = (picking: Promise<string | null>, field: "cli" | "home") =>
    picking.then(
      (value) => {
        if (value !== null) {
          dispatch({ type: field, value });
        }
      },
      (error: unknown) => dispatch({ type: "failed", message: toErrorView(error).message }),
    );
  return (
    <SetupView
      state={resource.state}
      form={form}
      onCli={(value) => dispatch({ type: "cli", value })}
      onHome={(value) => dispatch({ type: "home", value })}
      onSave={save}
      onBrowseCli={() => browse(api.pickFile(), "cli")}
      onBrowseHome={() => browse(api.pickFolder(), "home")}
      onOpen={onOpen}
      extra={extra}
      onRetry={resource.retry}
    />
  );
}
