import { useQuery } from "@tanstack/react-query";
import { chatHarnessesList, chatReasoning } from "../../api/chat";
import type { HarnessRow } from "./providers";
import type { SlashContext } from "./slash";

// The data the `/` menu reads besides the draft: the harness rows (with their provider state, UX-08i) and the efforts of
// the harness and model this chat answers with. Both are the queries the pickers already make, so the menu adds no call.

const NO_ROWS: HarnessRow[] = [];
const NO_LEVELS: string[] = [];

/** The rows of `chat harnesses list`, kept a minute; none while they load or when the PC refuses. */
export function useHarnessRows(enabled = true): HarnessRow[] {
  const rows = useQuery({ queryKey: ["chat-harness-rows"], queryFn: () => chatHarnessesList() as Promise<HarnessRow[]>, staleTime: 60_000, enabled });
  return rows.data ?? NO_ROWS;
}

/** The model as `chat reasoning --model` takes it: "default" leaves the choice to the harness. */
const modelArg = (model: string): string => (model === "default" ? "" : model);

export interface SlashInput {
  harness: string;
  model: string;
  effort: string;
  models: readonly string[];
  hasAgent: boolean;
  /** Off in the app, which has no `/` menu: nothing is read. */
  enabled: boolean;
}

export function useSlashContext({ harness, model, effort, models, hasAgent, enabled }: SlashInput): SlashContext | null {
  const rows = useHarnessRows(enabled);
  const levels = useQuery({
    queryKey: ["chat-reasoning", harness, modelArg(model)],
    queryFn: () => chatReasoning(harness, modelArg(model) || undefined),
    enabled: enabled && harness !== "",
    staleTime: 60_000,
  });
  if (!enabled) {
    return null;
  }
  return { rows, harness, model, effort, models, efforts: levels.data?.items ?? NO_LEVELS, hasAgent };
}
