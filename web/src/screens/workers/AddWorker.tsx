import { useReducer, useState } from "react";
import type { ViewedFrom, WorkersApi } from "../../design/contract/workers";
import { useTicker } from "../devices/useTicker";
import { NowProvider } from "../shared/clock";
import { INITIAL_ADD, addNameProblem, addReducer, addressOf, canCheck, failureOf, plainFingerprint, type AddFailure, type AddModel } from "./addWorker";
import { AddWorkerView } from "./AddWorkerView";

// Add worker as a container: Check runs `vth nodes add URL --code CODE --fp FP --check` (the main dials the address
// typed, through the fingerprint typed, and stores nothing); Add runs `vth nodes add ... --name NAME`. It counts the code
// down from the worker's answer, and a rate limit down from its retry_after. All the looks are in AddWorkerView.

export interface AddWorkerProps {
  api: WorkersApi;
  viewed: ViewedFrom;
  mainName: string;
  /** Put a text on the clipboard: the route does it. */
  copy: (text: string) => void;
  onOpenWorker: (id: string) => void;
  onWorkers: () => void;
  /** The clock, as an ISO time: the code and a rate limit count down against it. */
  now?: (() => string) | undefined;
  /** Where the flow starts (the tests). */
  start?: AddModel | undefined;
}

/** Seconds left of `total` counted from `since` (ms) to `now`; null with no start. */
export function secondsLeft(total: number, since: number | null, now: Date): number | null {
  if (since === null) {
    return null;
  }
  const passed = Math.max(0, now.getTime() - since) / 1000;
  return Math.max(0, Math.ceil(total - passed));
}

const wallClock = () => new Date().toISOString();

export function AddWorker({ api, viewed, mainName, copy, onOpenWorker, onWorkers, now: clock = wallClock, start }: AddWorkerProps) {
  const [model, dispatch] = useReducer(addReducer, start ?? INITIAL_ADD);
  const [copied, setCopied] = useState<string | null>(null);
  const [checkedAt, setCheckedAt] = useState<number | null>(null);
  const [lockedAt, setLockedAt] = useState<number | null>(null);
  const now = useTicker(clock);
  const stamp = () => new Date(clock()).getTime();
  const codeLeft = model.probe ? (secondsLeft(model.probe.code_seconds_left, checkedAt, now) ?? model.probe.code_seconds_left) : null;
  const lock = model.failure?.kind === "RATE_LIMITED" ? model.failure.detail.retry_after ?? 60 : null;
  const lockLeft = lock === null ? null : (secondsLeft(lock, lockedAt, now) ?? lock);

  const failed = (failure: AddFailure) => {
    if (failure.kind === "RATE_LIMITED") {
      setLockedAt(stamp());
    }
    dispatch({ type: "failed", failure });
  };
  const check = () => {
    if (!canCheck(model, lockLeft)) {
      dispatch({ type: "attempt" });
      return undefined;
    }
    return api.probe(addressOf(model.url), model.code, plainFingerprint(model.fingerprint)).then(
      (probe) => {
        setCheckedAt(stamp());
        dispatch({ type: "checked", probe });
      },
      (error: unknown) => failed(failureOf(error, "check")),
    );
  };
  const add = () => {
    if (!model.probe || addNameProblem(model) !== null) {
      dispatch({ type: "attempt" });
      return undefined;
    }
    return api.add({ url: addressOf(model.url), code: model.code, fingerprint: plainFingerprint(model.fingerprint), name: model.name.trim() }).then(
      (worker) => dispatch({ type: "added", worker }),
      (error: unknown) => failed(failureOf(error, "add")),
    );
  };

  return (
    <NowProvider now={now}>
    <AddWorkerView
      model={model}
      viewed={viewed}
      mainName={mainName}
      copied={copied}
      codeLeft={codeLeft}
      lockLeft={lockLeft}
      onCopy={(text) => {
        copy(text);
        setCopied(text);
      }}
      onNext={() => dispatch({ type: "next" })}
      onBack={() => dispatch({ type: "back" })}
      onUrl={(text) => dispatch({ type: "url", text })}
      onCode={(text) => dispatch({ type: "code", text })}
      onFingerprint={(text) => dispatch({ type: "fingerprint", text })}
      onName={(text) => dispatch({ type: "name", text })}
      onCheck={check}
      onMatch={() => dispatch({ type: "match" })}
      onDiffer={() => dispatch({ type: "differ" })}
      onAdd={add}
      onRestart={() => {
        setCheckedAt(null);
        setLockedAt(null);
        dispatch({ type: "restart" });
      }}
      onOpenWorker={onOpenWorker}
      onWorkers={onWorkers}
    />
    </NowProvider>
  );
}
