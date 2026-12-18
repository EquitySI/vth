import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./queuelist.module.css";

// The follow-ups that wait (UX-05), above the composer: written while the agent was busy, sent in order when the
// turn ends. Each row can be edited in place, removed, or sent now (which stops the turn that runs).

export interface QueueRow {
  id: string;
  text: string;
  /** How many files go with it. */
  files: number;
}

export interface QueueListProps {
  items: readonly QueueRow[];
  onEdit: (id: string, text: string) => void;
  onRemove: (id: string) => void;
  onSendNow: (id: string) => void;
  /** Stop was pressed: the follow-ups wait for Send now or Resume. */
  paused?: boolean | undefined;
  onResume?: (() => void) | undefined;
  /** One of the rows is being edited from the start (the gallery). */
  editing?: string | null | undefined;
}

export function QueueList({ items, onEdit, onRemove, onSendNow, paused = false, onResume, editing: first = null }: QueueListProps) {
  const { platform } = useDevice();
  const heading = useId();
  const [editing, setEditing] = useState<string | null>(first);
  const [text, setText] = useState(() => items.find((row) => row.id === first)?.text ?? "");
  // Pressing Edit moves the focus into the field; a row drawn open from the start leaves it where it is.
  const field = useRef<HTMLInputElement>(null);
  const pressed = useRef(false);
  useEffect(() => {
    if (editing !== null && pressed.current) {
      field.current?.focus();
    }
    pressed.current = false;
  }, [editing]);
  if (items.length === 0) {
    return null;
  }
  const touch = platform === "app" || undefined;
  const save = (id: string) => {
    if (text.trim() !== "") {
      onEdit(id, text.trim());
    }
    setEditing(null);
  };
  const onKey = (event: KeyboardEvent<HTMLInputElement>, id: string) => {
    if (event.key === "Enter" && !event.nativeEvent.isComposing) {
      event.preventDefault();
      save(id);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      setEditing(null);
    }
  };
  return (
    <section className={css.queue} aria-labelledby={heading}>
      <div className={css.head}>
        <h2 id={heading} className={css.title}>
          {`Queued follow-ups (${items.length})`}
        </h2>
        {paused ? (
          <>
            <span className={css.paused} role="status">
              Paused: Send now or Resume
            </span>
            {onResume ? (
              <button type="button" className={css.resume} data-touch={touch} onClick={onResume}>
                Resume
              </button>
            ) : null}
          </>
        ) : null}
      </div>
      <ol className={css.rows}>
        {items.map((row, at) => (
          <li key={row.id} className={css.row} data-editing={editing === row.id || undefined}>
            <span className={css.order} aria-hidden="true">
              {at + 1}
            </span>
            {editing === row.id ? (
              <>
                <input
                  ref={field}
                  className={css.input}
                  data-touch={touch}
                  aria-label={`Edit follow-up ${at + 1}`}
                  value={text}
                  onChange={(event) => setText(event.target.value)}
                  onKeyDown={(event) => onKey(event, row.id)}
                />
                <button type="button" className={css.action} data-touch={touch} onClick={() => save(row.id)}>
                  Save
                </button>
                <button type="button" className={css.action} data-touch={touch} onClick={() => setEditing(null)}>
                  Cancel
                </button>
              </>
            ) : (
              <>
                <span className={css.text} title={row.text} dir="auto">
                  {row.text}
                </span>
                {row.files > 0 ? (
                  <span className={css.files}>
                    <Icon name="file" size={14} />
                    {row.files}
                  </span>
                ) : null}
                <button
                  type="button"
                  className={css.action}
                  data-touch={touch}
                  aria-label={`Edit follow-up ${at + 1}`}
                  title="Edit"
                  onClick={() => {
                    setText(row.text);
                    pressed.current = true;
                    setEditing(row.id);
                  }}
                >
                  {touch ? <Icon name="edit" size={18} /> : "Edit"}
                </button>
                <button type="button" className={css.action} data-touch={touch} aria-label={`Remove follow-up ${at + 1}`} title="Remove" onClick={() => onRemove(row.id)}>
                  {touch ? <Icon name="trash" size={18} /> : "Remove"}
                </button>
                <button type="button" className={css.now} data-touch={touch} aria-label={`Send now: follow-up ${at + 1}`} onClick={() => onSendNow(row.id)}>
                  Send now
                </button>
              </>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
