import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import { Badge, Notice } from "./feedback";
import { Button, TextField } from "./controls";
import { CopyCode } from "./copycode";
import { Icon, type IconName } from "./icons";
import css from "./installrow.module.css";
import { PAIR_CODE_LENGTH, STAGE_SHORT, codeComplete, panelOpen, stageText, stagesOf, type InstallProgressView, type InstallState } from "./installstate";
import { LogPanel } from "./logpanel";
import { OwnerBadge, PluginId, type OwnerBadgeTier } from "./ownerbadge";
import { Spinner } from "./spinner";

// Install in place (UX11-19): one row of a plugin a place offers, and the panel that opens under it while it installs.
// The row is drawn from one state value (`InstallState`), so the places that install (Datasets, Profiles, Add account,
// the venues, Optimize) look and behave the same. No modal: pairing, the confirm block, the progress with its stages,
// percent, log and Cancel, done, failed with Retry, cancelled and refused all open in place under the row.

export interface InstallItemView {
  id: string;
  title: string;
  /** The id as a person reads it: the owner muted, then the name. A built-in method has no owner. */
  owner: string | null;
  name: string;
  summary: string;
  icon: IconName;
  tier: OwnerBadgeTier;
  /** The version offered, or the one installed; "" for a built-in method. */
  version: string;
  installed: boolean;
  /** Installed, and it loads only after a restart: the sentence that says which. "" when it loads now. */
  restart: string;
  /** This place cannot install it yet: one sentence why. Null when it can. */
  unavailable: string | null;
  /** Drawn as an example, the catalog has no such entry: the chip Example beside the tier. */
  example?: boolean | undefined;
}

export interface InstallRowProps {
  item: InstallItemView;
  state: InstallState;
  /** Where the item shows once it is installed: "VN30 daily is listed with the datasets." */
  doneNote?: string | undefined;
  /** The command that was copied just now: its Copy button says Copied. */
  copied?: string | null | undefined;
  /** Draw the spinners still (tests, screenshots). */
  still?: boolean | undefined;
  onInstall: () => unknown;
  onCode: (value: string) => void;
  onPair: () => unknown;
  onAskCode: () => unknown;
  onConfirm: () => unknown;
  /** Leave the pairing or the confirm block: nothing ran. */
  onCancel: () => void;
  /** Ask the running change to stop. */
  onStop: () => unknown;
  onClose: () => void;
  onRetry: () => unknown;
  onCopy: (text: string) => void;
}

/** The cell at the end of the row: what can be done now, or what is happening. */
function ActionCell({ item, state, still, onInstall, onRetry }: Pick<InstallRowProps, "item" | "state" | "still" | "onInstall" | "onRetry">) {
  if (item.unavailable !== null) {
    return (
      <>
        <Badge label="Not available yet" tone="warning" icon="info" quiet />
        <Button size="sm" variant="secondary" icon="download" label="Install" context={item.title} disabled onPress={onInstall} />
      </>
    );
  }
  if (state.step === "running") {
    return (
      <span className={css.working}>
        <Spinner size="sm" still={still} />
        <span>{`Installing, ${state.progress.percent}%`}</span>
      </span>
    );
  }
  if (state.step === "failed") {
    return (
      <>
        <Badge label="Failed" tone="danger" icon="alert" />
        <Button size="sm" variant="secondary" icon="refresh" label="Retry" context={item.title} onPress={onRetry} />
      </>
    );
  }
  if (item.installed || state.step === "done") {
    const restart = state.step === "done" ? state.restart || item.restart : item.restart;
    return restart !== "" ? (
      <Badge label="Installed, restart needed" tone="warning" icon="refresh" />
    ) : (
      <span className={css.installed}>
        <Icon name="check" size={14} />
        <span>Installed</span>
      </span>
    );
  }
  if (state.step === "pair" || state.step === "confirm") {
    return <span className={css.waiting}>{state.step === "pair" ? "Pair below" : "Confirm below"}</span>;
  }
  return (
    <Button
      size="sm"
      variant="secondary"
      icon="download"
      label={state.step === "preparing" ? "Preparing..." : "Install"}
      context={item.title}
      busy={state.step === "preparing"}
      onPress={onInstall}
    />
  );
}

export interface InstallProgressProps {
  /** The thing that installs, for the names a screen reader reads. */
  title: string;
  progress: InstallProgressView;
  tone: "running" | "done" | "failed";
  still?: boolean | undefined;
}

/** The bar, the percent and the stage in words, the stages, and the log. */
export function InstallProgress({ title, progress, tone, still = false }: InstallProgressProps) {
  const stages = stagesOf(progress, tone === "failed", tone === "done");
  const words = tone === "done" ? "Done" : stageText(progress.stage);
  return (
    <div className={css.progress}>
      <div className={css.barLine}>
        <div
          className={css.track}
          role="progressbar"
          aria-label={`Install progress of ${title}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progress.percent}
          aria-valuetext={`${progress.percent}%, ${words}`}
        >
          <span className={css.fill} data-tone={tone} data-still={still || undefined} style={{ width: `${progress.percent}%` }} />
        </div>
        <span className={css.percent}>{`${progress.percent}%`}</span>
        <span className={css.stageWords}>{words}</span>
      </div>
      <ol className={css.stages} aria-label={`Stages of the install of ${title}`}>
        {stages.map((stage, at) => (
          <li key={stage.id} className={css.stage} data-stage={stage.state} aria-current={stage.state === "current" ? "step" : undefined}>
            <span className={css.mark} aria-hidden="true">
              {stage.state === "done" ? <Icon name="check" size={14} /> : stage.state === "failed" ? <Icon name="alert" size={14} /> : at + 1}
            </span>
            <span>{STAGE_SHORT[stage.id]}</span>
            <span className={css.hidden}>{stage.state === "done" ? "Done" : stage.state === "current" ? "Current" : stage.state === "failed" ? "Failed" : "Next"}</span>
          </li>
        ))}
      </ol>
      <LogPanel label={`Install log of ${title}`} lines={progress.log} rows={6} />
    </div>
  );
}

/** The heading of the panel for a state. */
function headingOf(item: InstallItemView, state: InstallState): string {
  const name = `${item.title} ${item.version}`.trim();
  switch (state.step) {
    case "pair":
      return "Pair this page first";
    case "confirm":
      return `Confirm the install of ${name}`;
    case "running":
      return `Installing ${name}`;
    case "done":
      return `Installed ${name}`;
    case "failed":
      return `The install of ${name} failed`;
    case "cancelled":
      return `The install of ${name} was cancelled`;
    case "refused":
      return "Install at the PC's terminal";
    case "error":
      return `The install of ${item.title} did not start`;
    default:
      return item.title;
  }
}

function PairBody(props: InstallRowProps & { state: Extract<InstallState, { step: "pair" }> }) {
  const { state } = props;
  const stale = state.problem === "expired" || state.problem === "locked";
  const wrong =
    state.problem === "wrong" ? (state.triesLeft === null ? "That code is not right. Check it in the vth terminal." : `That code is not right. Tries left: ${state.triesLeft}.`) : undefined;
  return (
    <>
      <p className={css.lead}>
        Installing changes this PC, so this page must be paired first. The vth server prints an 8-character code in the
        terminal where vth serve runs; type it here. The pairing lasts 15 minutes.
      </p>
      {state.asking ? (
        <span className={css.working}>
          <Spinner size="sm" still={props.still} />
          <span>Asking the terminal for a code...</span>
        </span>
      ) : null}
      {state.problem === "expired" ? (
        <Notice tone="warning" title="The code expired">
          A code is good for 2 minutes. Ask for a new code, then type the one the terminal shows.
        </Notice>
      ) : null}
      {state.problem === "locked" ? (
        <Notice tone="warning" title="Too many wrong codes">
          That code no longer works. Ask for a new code, then type the one the terminal shows.
        </Notice>
      ) : null}
      <div className={css.pairLine}>
        <TextField
          label="Pairing code"
          value={state.code}
          onChange={props.onCode}
          placeholder="Pairing code, 8 characters"
          compact
          mono
          maxLength={PAIR_CODE_LENGTH + 2}
          autoComplete="one-time-code"
          error={wrong}
          disabled={state.busy || state.asking || stale}
        />
        {stale ? (
          <Button variant="primary" icon="refresh" label="Ask for a new code" onPress={props.onAskCode} />
        ) : (
          <Button variant="primary" icon="link" label={state.busy ? "Pairing..." : "Pair"} busy={state.busy} disabled={!codeComplete(state.code) || state.asking} onPress={props.onPair} />
        )}
        <Button variant="link" label="Cancel" disabled={state.busy} onPress={props.onCancel} />
      </div>
    </>
  );
}

function ConfirmBody(props: InstallRowProps & { state: Extract<InstallState, { step: "confirm" }> }) {
  const { item, state } = props;
  const { confirm } = state;
  return (
    <>
      {state.paired ? <Badge label="Paired" tone="success" icon="check" announce /> : null}
      {confirm.runsCode ? <Notice tone="warning" icon="terminal" title="This runs code on this computer with your rights" /> : null}
      <dl className={css.facts}>
        <dt>Package</dt>
        <dd>
          <code translate="no">{confirm.installs}</code>
          <span className={css.muted}>{` from ${confirm.from}`}</span>
        </dd>
        <dt>Permissions</dt>
        <dd>
          {confirm.permissions.length === 0 ? (
            <span className={css.muted}>None asked for</span>
          ) : (
            <ul className={css.plain}>
              {confirm.permissions.map((permission) => (
                <li key={permission}>{permission}</li>
              ))}
            </ul>
          )}
        </dd>
        <dt>Hosts</dt>
        <dd>
          {confirm.hosts.length === 0 ? (
            <span className={css.muted}>Connects to nothing</span>
          ) : (
            <ul className={css.plain} aria-label={`${item.title} may reach`}>
              {confirm.hosts.map((host) => (
                <li key={host}>
                  <code translate="no">{host}</code>
                </li>
              ))}
            </ul>
          )}
        </dd>
      </dl>
      <div className={css.buttons}>
        <Button variant="primary" icon="download" label={state.busy ? "Installing..." : "Confirm and install"} busy={state.busy} onPress={props.onConfirm} />
        <Button variant="link" label="Cancel" disabled={state.busy} onPress={props.onCancel} />
      </div>
    </>
  );
}

function RunningBody(props: InstallRowProps & { state: Extract<InstallState, { step: "running" }> }) {
  const { item, state } = props;
  return (
    <>
      <InstallProgress title={item.title} progress={state.progress} tone="running" still={props.still} />
      <div className={css.buttons}>
        <Button
          variant="secondary"
          size="sm"
          icon="stop"
          label={state.cancel === "requested" ? "Cancelling..." : "Cancel"}
          context={item.title}
          busy={state.cancel === "requested"}
          disabled={state.cancel === "too_late"}
          onPress={props.onStop}
        />
        {state.cancel === "too_late" ? <Badge label="Too late to cancel: it is installing" tone="warning" icon="info" announce /> : null}
      </div>
    </>
  );
}

function Panel(props: InstallRowProps & { headingId: string; heading: RefObject<HTMLHeadingElement | null> }) {
  const { item, state, still = false, headingId, heading } = props;
  let body: ReactNode = null;
  if (state.step === "pair") {
    body = <PairBody {...props} state={state} />;
  } else if (state.step === "confirm") {
    body = <ConfirmBody {...props} state={state} />;
  } else if (state.step === "running") {
    body = <RunningBody {...props} state={state} />;
  } else if (state.step === "done") {
    body = (
      <>
        <Notice tone={state.restart ? "warning" : "success"} icon={state.restart ? "refresh" : "check"} title={state.restart ? "Installed, restart needed" : "Installed"}>
          {state.restart || props.doneNote || "It is ready to use."}
        </Notice>
        <InstallProgress title={item.title} progress={state.progress} tone="done" still={still} />
        <div className={css.buttons}>
          <Button variant="secondary" size="sm" label="Close" onPress={props.onClose} />
        </div>
      </>
    );
  } else if (state.step === "failed" || state.step === "cancelled") {
    const failed = state.step === "failed";
    body = (
      <>
        <Notice tone={failed ? "danger" : "warning"} title={failed ? state.error : "Cancelled"}>
          {failed ? "Nothing was installed: this PC is as it was. The last lines of the output are in the log." : "Nothing was installed: this PC is as it was."}
        </Notice>
        <InstallProgress title={item.title} progress={failed ? { ...state.progress, log: state.progress.log.slice(-5) } : state.progress} tone="failed" still={still} />
        <div className={css.buttons}>
          <Button variant="primary" size="sm" icon="refresh" label="Retry" context={item.title} onPress={props.onRetry} />
          <Button variant="link" label="Close" onPress={props.onClose} />
        </div>
      </>
    );
  } else if (state.step === "refused") {
    body = (
      <>
        <Notice tone="warning" icon="terminal" title={state.reason} />
        <CopyCode label="Install command" value={state.command} wrap copied={props.copied === state.command} onCopy={() => props.onCopy(state.command)} />
        <div className={css.buttons}>
          <Button variant="link" label="Close" onPress={props.onClose} />
        </div>
      </>
    );
  } else if (state.step === "error") {
    body = (
      <>
        <Notice tone="danger" title={state.message} />
        <div className={css.buttons}>
          <Button variant="primary" size="sm" icon="refresh" label="Retry" context={item.title} onPress={props.onRetry} />
          <Button variant="link" label="Close" onPress={props.onClose} />
        </div>
      </>
    );
  }
  return (
    <section className={css.panel} data-step={state.step} aria-labelledby={headingId}>
      <h3 ref={heading} id={headingId} className={css.panelHeading} tabIndex={-1}>
        {headingOf(item, state)}
      </h3>
      {body}
    </section>
  );
}

/** One plugin: its row and, while it installs, its panel. */
export function InstallRow(props: InstallRowProps) {
  const { item, state } = props;
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const seen = useRef(state.step);
  // The focus moves to the panel's heading when it opens or turns to another step, never on the first drawing.
  useEffect(() => {
    if (seen.current !== state.step) {
      seen.current = state.step;
      if (panelOpen(state)) {
        heading.current?.focus();
      }
    }
  }, [state]);
  const note = item.unavailable ?? (item.installed && item.restart !== "" && state.step === "idle" ? item.restart : null);
  return (
    <li className={css.item} data-open={panelOpen(state) || undefined}>
      <div className={css.row}>
        <span className={css.icon} aria-hidden="true">
          <Icon name={item.icon} size={16} />
        </span>
        <span className={css.main}>
          <span className={css.title}>{item.title}</span>
          <PluginId owner={item.owner} name={item.name} single />
          <span className={css.summary} title={item.summary}>
            {item.summary}
          </span>
        </span>
        <span className={css.tier}>
          <OwnerBadge tier={item.tier} />
          {item.example ? <Badge label="Example" tone="warning" icon="info" quiet /> : null}
        </span>
        <span className={css.version} translate="no">
          {item.version || "-"}
        </span>
        <span className={css.action}>
          <ActionCell item={item} state={state} still={props.still} onInstall={props.onInstall} onRetry={props.onRetry} />
        </span>
      </div>
      {note ? <p className={css.note}>{note}</p> : null}
      {panelOpen(state) ? <Panel {...props} headingId={headingId} heading={heading} /> : null}
    </li>
  );
}

export interface InstallListProps {
  /** The section's heading: "Dataset plugins". */
  title: string;
  /** One line under the heading: what these are and where they come from. */
  subtitle?: string | undefined;
  /** Beside the heading: the count. */
  aside?: ReactNode | undefined;
  /** Above the rows: the offline notice, the reason this page cannot install. */
  notice?: ReactNode | undefined;
  /** Drawn instead of the rows when there are none: the empty state, the error. */
  empty?: ReactNode | undefined;
  children?: ReactNode | undefined;
}

/** The section that holds the rows of a place: a heading, a line, and the rows as one list. */
export function InstallList({ title, subtitle, aside, notice, empty, children }: InstallListProps) {
  const headingId = useId();
  const rows = Array.isArray(children) ? children.length > 0 : children !== null && children !== undefined && children !== false;
  return (
    <section className={css.section} aria-labelledby={headingId}>
      <header className={css.head}>
        <h2 id={headingId} className={css.heading}>
          {title}
        </h2>
        {aside ? <span className={css.aside}>{aside}</span> : null}
      </header>
      {subtitle ? <p className={css.subtitle}>{subtitle}</p> : null}
      {notice}
      {rows ? <ul className={css.list}>{children}</ul> : empty}
    </section>
  );
}
