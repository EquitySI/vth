import type { ChatSession, HarnessChoice } from "../../design/contract/chat";
import type { Option } from "../../design/primitives";
import { harnessText } from "./format";

// The harness and model of an open chat as data: grouped by harness, one that is not ready disabled with its reason.

export interface Engine {
  harness: string;
  model: string;
}

export const engineValue = (engine: Engine): string => `${engine.harness}:${engine.model || "default"}`;

/** What a chat sends with: the harness and model picked for it, else the session's own. */
export function engineOf(session: Pick<ChatSession, "id" | "harness" | "model">, engines: Record<string, string>): Engine {
  const picked = engines[session.id];
  if (!picked) {
    return { harness: session.harness, model: session.model || "default" };
  }
  const at = picked.indexOf(":");
  return { harness: picked.slice(0, at), model: picked.slice(at + 1) };
}

export function engineOptions(harnesses: readonly HarnessChoice[], current: Engine): Option[] {
  const known = harnesses.some((harness) => harness.name === current.harness);
  const all: HarnessChoice[] = known
    ? [...harnesses]
    : [...harnesses, { name: current.harness, display_name: current.harness, ready: true, reason: null, login_hint: null, models: [] }];
  return all.flatMap((harness) => {
    const models = harness.name === current.harness && !harness.models.includes(current.model) ? [...harness.models, current.model] : harness.models;
    return models.map((model) => ({
      value: engineValue({ harness: harness.name, model }),
      label: harnessText({ harness: harness.name, model }),
      hint: model === "default" ? "default model" : undefined,
      group: harness.display_name,
      disabled: !harness.ready,
      detail: harness.ready ? undefined : (harness.reason ?? "Not ready"),
    }));
  });
}
