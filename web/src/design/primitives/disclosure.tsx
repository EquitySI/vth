import { useId, useState, type ReactNode } from "react";
import { useDevice } from "./device";
import { Icon } from "./icons";
import css from "./disclosure.module.css";

// A closed fold: one line to open it, the content under it. Opening or closing never changes what the content says.

export interface DisclosureProps {
  /** The line that opens it. */
  label: string;
  /** A short line beside the label. */
  note?: string | undefined;
  defaultOpen?: boolean | undefined;
  children: ReactNode;
}

export function Disclosure({ label, note, defaultOpen = false, children }: DisclosureProps) {
  const { platform } = useDevice();
  const [open, setOpen] = useState(defaultOpen);
  const id = useId();
  return (
    <div className={css.fold}>
      <button
        type="button"
        className={css.head}
        data-touch={platform === "app" || undefined}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
        <span className={css.label}>{label}</span>
        {note ? <span className={css.note}>{note}</span> : null}
      </button>
      {open ? (
        <div id={id} className={css.body}>
          {children}
        </div>
      ) : null}
    </div>
  );
}
