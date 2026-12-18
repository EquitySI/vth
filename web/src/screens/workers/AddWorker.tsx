import { useReducer, useState } from "react";
import type { ViewedFrom, WorkersApi } from "../../design/contract/workers";
import { INITIAL_ADD, addReducer, addressOf, canCheck, failureOf, plainFingerprint, type AddModel } from "./addWorker";
import { AddWorkerView } from "./AddWorkerView";

// Add worker as a container: Next checks the three fields, Add runs `vth nodes add URL --code CODE --fp FINGERPRINT`,
// which pairs and stores the worker in one call. All the looks are in AddWorkerView.

export interface AddWorkerProps {
  api: WorkersApi;
  viewed: ViewedFrom;
  mainName: string;
  /** Put a text on the clipboard: the route does it. */
  copy: (text: string) => void;
  onOpenWorker: (id: string) => void;
  onWorkers: () => void;
  /** Where the flow starts (the tests). */
  start?: AddModel | undefined;
}

export function AddWorker({ api, viewed, mainName, copy, onOpenWorker, onWorkers, start }: AddWorkerProps) {
  const [model, dispatch] = useReducer(addReducer, start ?? INITIAL_ADD);
  const [copied, setCopied] = useState<string | null>(null);

  const check = () => {
    if (!canCheck(model)) {
      dispatch({ type: "attempt" });
      return;
    }
    dispatch({ type: "checked" });
  };
  const add = () =>
    api.add({ url: addressOf(model.url), code: model.code, fingerprint: plainFingerprint(model.fingerprint), name: "" }).then(
      (worker) => dispatch({ type: "added", worker }),
      (error: unknown) => dispatch({ type: "failed", failure: failureOf(error, "add") }),
    );

  return (
    <AddWorkerView
      model={model}
      viewed={viewed}
      mainName={mainName}
      copied={copied}
      onCopy={(text) => {
        copy(text);
        setCopied(text);
      }}
      onNext={() => dispatch({ type: "next" })}
      onBack={() => dispatch({ type: "back" })}
      onUrl={(text) => dispatch({ type: "url", text })}
      onCode={(text) => dispatch({ type: "code", text })}
      onFingerprint={(text) => dispatch({ type: "fingerprint", text })}
      onCheck={check}
      onMatch={() => dispatch({ type: "match" })}
      onDiffer={() => dispatch({ type: "differ" })}
      onAdd={add}
      onRestart={() => dispatch({ type: "restart" })}
      onOpenWorker={onOpenWorker}
      onWorkers={onWorkers}
    />
  );
}
