import { useT } from "../../../i18n";
import { WORKER_STATE_LOOK } from "./workerstate";
import css from "./nodename.module.css";
import type { WorkerState } from "../../../design/contract/workers";

// The node a schedule or a run names (FINAL-15): the main, muted with the word "main", or a worker's name with a dot and
// the word of its state. The word is always there: the dot is for the eye only. The name is a name: never translated. As a link it opens the node's page; in a
// table it is a tab stop only when its row has the focus.

export interface NodeNameProps {
  name: string;
  /** "main" for the main; a worker's state otherwise; left out when it is not known (a past run): the name alone. */
  state?: WorkerState | "main" | undefined;
  /** Leave out the state's word (the run tables say only the name). */
  bare?: boolean | undefined;
  onPress?: (() => void) | undefined;
  /** As a link, the name read out is "<name> <context>": "gpu-box worker page". */
  context?: string | undefined;
  tab?: 0 | -1 | undefined;
}

export function NodeName({ name, state, bare, onPress, context = "worker page", tab }: NodeNameProps) {
  const t = useT();
  const main = state === "main";
  const look = main || state === undefined ? null : WORKER_STATE_LOOK[state];
  const word = main ? "main" : (look?.label ?? "");
  const text = onPress ? (
    <button type="button" className={`${css.link} ${css.name}`} tabIndex={tab} aria-label={`${name} ${t(context)}`} onClick={onPress}>
      <span translate="no" title={name}>{name}</span>
    </button>
  ) : (
    <span className={css.name} translate="no" title={name}>
      {name}
    </span>
  );
  return (
    <span className={css.node} data-tone={look?.tone} data-main={main || undefined}>
      {look ? <span className={css.dot} aria-hidden="true" /> : null}
      {text}
      {main || (look && !bare) ? <span className={css.word}>{word}</span> : null}
    </span>
  );
}
