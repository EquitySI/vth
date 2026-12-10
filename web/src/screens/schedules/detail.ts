import type { RunRange } from "../../design/contract/schedules";
import type { DetailUi } from "./ScheduleDetailView";
import { initialDetailUi } from "./ScheduleDetailView";

// The state of one open schedule that is not data: which question is asked, whether Run now is running, whether a
// request waits, and the answer that refused. Pure, so the gallery draws a state with it and a test checks it.

export type DetailAction =
  | { type: "ask"; confirm: "delete" | "run" }
  | { type: "range"; range: RunRange }
  | { type: "more" }
  | { type: "cancel" }
  | { type: "busy" }
  | { type: "done" }
  | { type: "start" }
  | { type: "finished" }
  | { type: "refused"; message: string }
  | { type: "dismiss" };

export function detailReducer(ui: DetailUi, action: DetailAction): DetailUi {
  switch (action.type) {
    case "range":
      return { ...ui, range: action.range };
    case "more":
      return { ...ui, pages: ui.pages + 1 };
    case "ask":
      return { ...ui, confirm: action.confirm, refusal: null };
    case "cancel":
      return { ...ui, confirm: null };
    case "busy":
      return { ...ui, busy: true, refusal: null };
    case "done":
      return { ...ui, busy: false, confirm: null };
    case "start":
      return { ...ui, confirm: null, running: true, refusal: null };
    case "finished":
      return { ...ui, running: false };
    case "refused":
      return { ...ui, busy: false, confirm: null, running: false, refusal: action.message };
    case "dismiss":
      return { ...ui, refusal: null };
  }
}

export { initialDetailUi };
