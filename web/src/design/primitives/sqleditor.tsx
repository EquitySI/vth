import { useId, useRef } from "react";
import { useDevice } from "./device";
import css from "./sqleditor.module.css";

export interface SqlEditorProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  /** Ctrl+Enter, or Cmd+Enter. */
  onRun: () => void;
  /** The last run was refused: the box says so, and the screen says why in words. */
  invalid?: boolean | undefined;
  /** Lines shown before the editor grows; it grows to twice this, then scrolls. */
  rows?: number | undefined;
  hint?: string | undefined;
}

/** A field for one query: monospaced, with line numbers, not wrapped, run from the keyboard. Tab leaves it. */
export function SqlEditor({ label, value, onChange, onRun, invalid, rows = 5, hint }: SqlEditorProps) {
  const id = useId();
  const gutter = useRef<HTMLDivElement>(null);
  const { platform } = useDevice();
  const lines = value.split("\n").length;
  return (
    <div className={css.field}>
      <label className={css.label} htmlFor={id}>
        {label}
      </label>
      <div className={css.box} data-touch={platform === "app" || undefined} data-invalid={invalid || undefined}>
        <div className={css.gutter} ref={gutter} aria-hidden="true">
          {Array.from({ length: Math.max(rows, lines) }, (_, index) => (
            <span key={index} className={css.number}>
              {index + 1}
            </span>
          ))}
        </div>
        <textarea
          id={id}
          className={css.code}
          rows={Math.min(rows * 2, Math.max(rows, lines))}
          wrap="off"
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          value={value}
          aria-invalid={invalid || undefined}
          aria-describedby={hint ? `${id}-hint` : undefined}
          onChange={(event) => onChange(event.target.value)}
          onScroll={(event) => {
            if (gutter.current) {
              gutter.current.scrollTop = event.currentTarget.scrollTop;
            }
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.preventDefault();
              onRun();
            }
          }}
        />
      </div>
      {hint ? (
        <span id={`${id}-hint`} className={css.hint}>
          {hint}
        </span>
      ) : null}
    </div>
  );
}
