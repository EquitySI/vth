import type { ReactNode } from "react";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import css from "./attachtile.module.css";

// One file of a message (UX-05): a tile with a thumbnail or the icon of its kind, its name and size, a corner label
// "#1" that the text can point at ("Image #1"), an x to take it away, and a state: uploading (a ring), ready, or an
// error in words with Retry when trying again can help. Nothing is read from the file: the thumbnail is a drawing.

export type TileKind = "image" | "text" | "pdf" | "data" | "run" | "dataset";

const ICONS: Record<TileKind, IconName> = { image: "image", text: "file", pdf: "book2", data: "database", run: "runs", dataset: "database" };

export interface AttachTileProps {
  /** 1 and up: the number in the corner and in the text. */
  index: number;
  name: string;
  /** "2.4 MB", or what a run or a dataset is. */
  size: string;
  kind: TileKind;
  state: "uploading" | "ready" | "error";
  /** 0 to 1 while uploading. */
  progress: number;
  /** In words, when the state is error. */
  error?: string | null | undefined;
  /** Trying again can work: the error is the upload's or the count's, not the file's. */
  retryable?: boolean | undefined;
  /** What to change when trying again cannot help (the file is too large, or of a type that is not taken). One line. */
  fix?: string | null | undefined;
  onRemove: () => void;
  onRetry?: (() => void) | undefined;
}

const RING = 2 * Math.PI * 9;

function Ring({ value }: { value: number }) {
  return (
    <svg className={css.progress} width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <circle cx="12" cy="12" r="9" className={css.progressTrack} />
      <circle cx="12" cy="12" r="9" className={css.progressValue} strokeDasharray={`${RING * Math.min(1, Math.max(0, value))} ${RING}`} transform="rotate(-90 12 12)" />
    </svg>
  );
}

export function AttachTile({ index, name, size, kind, state, progress, error, retryable, fix, onRemove, onRetry }: AttachTileProps) {
  const { platform } = useDevice();
  const percent = Math.round(progress * 100);
  const status: ReactNode =
    state === "uploading" ? (
      <span className={css.meta}>{`Uploading ${percent}%`}</span>
    ) : state === "error" ? (
      <span className={css.error}>{error}</span>
    ) : (
      <span className={css.meta}>{size}</span>
    );
  return (
    <div className={css.tile} data-state={state} data-kind={kind} role="group" aria-label={`File ${index}: ${name}`}>
      <span className={css.thumb} aria-hidden="true">
        {state === "uploading" ? <Ring value={progress} /> : <Icon name={state === "error" ? "alert" : ICONS[kind]} size={kind === "image" ? 24 : 18} />}
        <span className={css.number}>{`#${index}`}</span>
      </span>
      <span className={css.text}>
        <span className={css.name} title={name}>
          {name}
        </span>
        {status}
        {state === "error" && fix ? <span className={css.meta}>{fix}</span> : null}
        {state === "uploading" ? <progress className={css.bar} value={progress} max={1} aria-label={`Upload of ${name}`} /> : null}
      </span>
      {state === "error" && retryable && onRetry ? (
        <button type="button" className={css.retry} data-touch={platform === "app" || undefined} onClick={onRetry}>
          Retry
        </button>
      ) : null}
      <button type="button" className={css.remove} data-touch={platform === "app" || undefined} aria-label={`Remove ${name}`} title="Remove" onClick={onRemove}>
        <Icon name="close" size={14} />
      </button>
    </div>
  );
}
