import { useEffect, useReducer } from "react";
import type { ScheduleDetail, SchedulesApi, TriggerInput } from "../../design/contract/schedules";
import { toErrorView } from "../shared/resource";
import { ScheduleForm } from "./ScheduleForm";
import { NO_PREVIEW, formProblems, initialSchedulesUi, inputOfForm, previewOk, schedulesReducer, triggerOfForm, type ScheduleFormState } from "./schedules";

// The New and Edit form on its own, for a place that has no list state around it (the bot's Schedules tab): it keeps
// the form's state with the reducer of the Schedules page, asks `preview` 400 ms after the last change of the trigger
// (Spec 16 section 18.23) and saves with `add` or `edit`.

export interface ScheduleFormHostProps {
  api: SchedulesApi;
  form: ScheduleFormState;
  bots: readonly { id: string; name: string }[];
  harnesses: readonly string[];
  onSaved: (saved: ScheduleDetail) => void;
  onClose: () => void;
}

export function ScheduleFormHost({ api, form: initial, bots, harnesses, onSaved, onClose }: ScheduleFormHostProps) {
  const [ui, dispatch] = useReducer(schedulesReducer, { ...initialSchedulesUi, form: initial });
  const form = ui.form ?? initial;

  const triggerKey = JSON.stringify(triggerOfForm(form));
  useEffect(() => {
    const trigger = JSON.parse(triggerKey) as TriggerInput | null;
    if (trigger === null) {
      dispatch({ type: "preview", preview: NO_PREVIEW });
      return undefined;
    }
    const controller = new AbortController();
    dispatch({ type: "preview", preview: { ...NO_PREVIEW, status: "loading" } });
    const timer = setTimeout(() => {
      api.preview(trigger, controller.signal).then(
        (preview) => dispatch({ type: "preview", preview: previewOk(preview) }),
        (error: unknown) => {
          if (!controller.signal.aborted) {
            dispatch({ type: "preview", preview: { status: "error", text: "", times: [], message: toErrorView(error).message } });
          }
        },
      );
    }, 400);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [api, triggerKey]);

  const save = () => {
    const problems = formProblems(form);
    const input = inputOfForm(form);
    if (problems.length > 0 || input === null) {
      dispatch({ type: "formRefused", error: { code: "USAGE", message: "Check the fields.", problems, retryable: false, command: null } });
      return;
    }
    dispatch({ type: "sending" });
    api.save(input, form.base).then(onSaved, (error: unknown) => dispatch({ type: "formRefused", error: toErrorView(error) }));
  };

  return <ScheduleForm form={form} bots={bots} harnesses={harnesses} onField={(change) => dispatch({ type: "field", change })} onSave={save} onClose={onClose} />;
}
