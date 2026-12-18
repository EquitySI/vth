import { useId, useState, type ReactNode } from "react";
import { CodeView } from "./codeview";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import css from "./toolcall.module.css";
import { Spinner } from "./spinner";

// A tool call of a turn as a compact card: what kind it is, what it did (`Read src/mocks/runs.ts`), whether it runs,
// is done or failed (the word as well as the mark), how long it took. A press opens its input and output, 8 lines
// of each before "Show all". Consecutive calls are folded in one row, "4 tool calls", with the failed one marked.

export type ToolCallKind = "read" | "search" | "edit" | "run" | "fetch" | "mcp";
export type ToolCallStatus = "running" | "done" | "failed";

const KIND_ICON: Record<ToolCallKind, IconName> = { read: "file", search: "search", edit: "edit", run: "terminal", fetch: "globe", mcp: "plug" };
const STATUS_WORD: Record<ToolCallStatus, string> = { running: "Running", done: "Done", failed: "Failed" };
const VISIBLE_LINES = 8;

export interface ToolCallProps {
  kind: ToolCallKind;
  title: string;
  status: ToolCallStatus;
  /** "1.9 s"; none while it runs. */
  duration?: string | undefined;
  input: string;
  output: string;
  /** The reason in words when it failed. */
  error?: string | null | undefined;
  defaultOpen?: boolean | undefined;
}

function Part({ label, code, all }: { label: string; code: string; all: boolean }) {
  return (
    <div className={css.part}>
      <span className={css.partLabel}>{label}</span>
      <CodeView label={label} code={code} plain visibleLines={all ? undefined : VISIBLE_LINES} />
    </div>
  );
}

export function ToolCall({ kind, title, status, duration, input, output, error, defaultOpen = false }: ToolCallProps) {
  const { platform } = useDevice();
  const [open, setOpen] = useState(defaultOpen);
  const [all, setAll] = useState(false);
  const id = useId();
  const lines = Math.max(input.split("\n").length, output.split("\n").length);
  return (
    <div className={css.card} data-status={status}>
      <button
        type="button"
        className={css.head}
        data-touch={platform === "app" || undefined}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        <span className={css.kind}>
          <Icon name={KIND_ICON[kind]} size={14} />
        </span>
        <span className={css.title} dir="ltr" translate="no" title={title}>
          {title}
        </span>
        <span className={css.state} data-status={status}>
          {status === "running" ? <Spinner size="sm" /> : <Icon name={status === "done" ? "check" : "close"} size={14} />}
          <span>{STATUS_WORD[status]}</span>
          {duration ? <span className={css.time}>{duration}</span> : null}
        </span>
        <span className={css.chevron}>
          <Icon name={open ? "chevronUp" : "chevronDown"} size={14} />
        </span>
      </button>
      {open ? (
        <div id={id} className={css.body}>
          <Part label="Input" code={input} all={all} />
          {error ? (
            <p className={css.error}>{error}</p>
          ) : output !== "" ? (
            <Part label="Output" code={output} all={all} />
          ) : (
            <span className={css.partLabel}>No output yet</span>
          )}
          {lines > VISIBLE_LINES ? (
            <button type="button" className={css.more} onClick={() => setAll(!all)}>
              {all ? "Show less" : "Show all"}
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export interface ToolFoldProps {
  count: number;
  /** How many of them failed. */
  failed: number;
  /** Open from the start: while one of them runs. */
  defaultOpen?: boolean | undefined;
  children: ReactNode;
}

export function ToolFold({ count, failed, defaultOpen = false, children }: ToolFoldProps) {
  const { platform } = useDevice();
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={css.fold}>
      <button
        type="button"
        className={css.foldHead}
        data-touch={platform === "app" || undefined}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        <Icon name="terminal" size={14} />
        <span>{`${count} tool calls`}</span>
        {failed > 0 ? (
          <span className={css.failed}>
            <Icon name="close" size={14} />
            {`${failed} failed`}
          </span>
        ) : null}
        <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
      </button>
      {open ? (
        <div id={id} className={css.list}>
          {children}
        </div>
      ) : null}
    </div>
  );
}
