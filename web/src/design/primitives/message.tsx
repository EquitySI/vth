import type { ReactNode } from "react";
import { CopyButton } from "./chat";
import { Icon, type IconName } from "./icons";
import css from "./message.module.css";

// The two rows that carry words: what the person wrote (a bubble at the end side, its files under it as pills; a
// follow-up that waits for the agent is dashed and says "Queued") and what the agent answered (plain text without a
// bubble, a caret while it streams, and under it, on hover, the time, the harness, the model and the tokens).

export type FileKind = "image" | "text" | "pdf" | "data" | "run" | "dataset";

const FILE_ICON: Record<FileKind, IconName> = { image: "file", text: "file", pdf: "file", data: "database", run: "runs", dataset: "database" };

export interface SentFile {
  id: string;
  name: string;
  kind: FileKind;
  /** "48 KB". */
  size: string;
}

export interface UserBubbleProps {
  /** For a screen reader: "You, 07:56". */
  label: string;
  children: string;
  files?: readonly SentFile[] | undefined;
  /** Written while the agent was working: it waits its turn. */
  queued?: boolean | undefined;
}

export function UserBubble({ label, children, files = [], queued = false }: UserBubbleProps) {
  return (
    <article className={css.user} aria-label={label}>
      <div className={css.bubble} dir="auto" translate="no" data-queued={queued || undefined}>
        {children}
      </div>
      {files.length > 0 ? (
        <ul className={css.files} aria-label="Files">
          {files.map((file) => (
            <li key={file.id} className={css.file}>
              <Icon name={FILE_ICON[file.kind]} size={14} />
              <span className={css.fileName} translate="no">
                {file.name}
              </span>
              <span className={css.fileSize}>{file.size}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {queued ? (
        <span className={css.queued}>
          <Icon name="clock" size={14} />
          Queued
        </span>
      ) : null}
    </article>
  );
}

export interface OutputMessageProps {
  /** For a screen reader: "Chief of staff, 07:56". */
  label: string;
  /** The text, drawn by `RichText`. */
  children: ReactNode;
  /** What Copy puts on the clipboard; none while it streams. */
  copy?: string | undefined;
  /** The meta line: "07:56 · claude · Sonnet 5.5 · medium · 1.4k tokens". */
  meta?: string | undefined;
  /** The harness mark, before the meta line. */
  mark?: ReactNode;
  streaming?: boolean | undefined;
}

export function OutputMessage({ label, children, copy, meta, mark, streaming = false }: OutputMessageProps) {
  return (
    <article className={css.output} aria-label={label} data-streaming={streaming || undefined}>
      <div className={css.body}>{children}</div>
      {!streaming && (copy || meta) ? (
        <div className={css.foot}>
          {copy ? <CopyButton text={copy} /> : null}
          {meta ? (
            <span className={css.meta}>
              {mark}
              <span>{meta}</span>
            </span>
          ) : null}
        </div>
      ) : null}
    </article>
  );
}
