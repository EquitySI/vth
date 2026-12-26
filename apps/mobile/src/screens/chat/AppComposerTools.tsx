import { useState } from "react";
import type { HarnessRow } from "../../design/contract/providers";
import { ModelButton } from "../../design/primitives";
import { ModelSheet, type ModelStep } from "./ModelSheet";
import { harnessIn, levelName, modelIn, type EngineChoice } from "./modelSheet";

// The tools of the message box: one button that names the model and opens the model sheet.

export interface AppModelProps {
  harnesses: readonly HarnessRow[];
  value: EngineChoice;
  /** The models of the harness are on their way. */
  loading?: boolean | undefined;
  onEngine: (next: EngineChoice) => void;
  disabled?: boolean | undefined;
  /** Drawn open, at this step. */
  open?: ModelStep | undefined;
}

export function AppModel({ harnesses, value, loading = false, onEngine, disabled, open: drawn }: AppModelProps) {
  const [open, setOpen] = useState(drawn !== undefined);
  const harness = harnessIn(harnesses, value.harness);
  const model = modelIn(harness, value.model);
  // Without a list the harness answers with its own model.
  const name = model?.name ?? (loading ? "Loading models" : (harness?.name ?? value.harness));
  return (
    <>
      <ModelButton model={name} level={model && value.level !== null ? levelName(value.level) : null} disabled={disabled} onPress={() => setOpen(true)} />
      {open ? <ModelSheet harnesses={harnesses} value={value} loading={loading} start={drawn} onEngine={onEngine} onClose={() => setOpen(false)} /> : null}
    </>
  );
}
