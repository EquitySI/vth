import { Check, ChevronDown, X } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

export function Badge({ kind = "", children, title }: { kind?: "" | "up" | "down" | "accent" | "warn"; children: ReactNode; title?: string }) {
  return <span className={`badge ${kind}`} title={title}>{children}</span>;
}

export function Segmented<T extends string>({ value, options, onChange, label }: { value: T; options: { id: T; label: string }[]; onChange: (v: T) => void; label?: string }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => <button key={o.id} className={value === o.id ? "on" : ""} aria-pressed={value === o.id} onClick={() => onChange(o.id)}>{o.label}</button>)}
    </div>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: { value: T; options: { id: T; label: string; n?: number }[]; onChange: (v: T) => void }) {
  return (
    <div className="tabs" role="tablist">
      {options.map((o) => (
        <button key={o.id} role="tab" aria-selected={value === o.id} className={value === o.id ? "on" : ""} onClick={() => onChange(o.id)}>
          {o.label}{o.n != null && <span className="n"> ({o.n})</span>}
        </button>
      ))}
    </div>
  );
}

export function Stat({ label, children, tone = "" }: { label: string; children: ReactNode; tone?: string }) {
  return <div className="stat"><div className="k">{label}</div><div className={`v ${tone}`}>{children}</div></div>;
}

/** A button that opens a list of checkboxes; closes on an outside click or Escape. */
export function MultiSelect({ label, options, value, onChange }: { label: string; options: string[]; value: string[]; onChange: (v: string[]) => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const toggle = (o: string) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o]);
  return (
    <div className="relative" ref={box}>
      <button className={`chip ${value.length ? "on" : ""}`} aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen(!open)}>
        {label}{value.length ? ` · ${value.length}` : ""} <ChevronDown size={12} />
      </button>
      {open && (
        <div className="menu" role="listbox" aria-label={label}>
          {options.length === 0 && <div className="px-2 py-1 text-muted">Nothing to choose.</div>}
          {options.map((o) => (
            <label key={o}><input type="checkbox" checked={value.includes(o)} onChange={() => toggle(o)} />{o}</label>
          ))}
          {value.length > 0 && <button className="mt-1 w-full rounded-md px-2 py-1 text-left text-xs text-muted hover:bg-hover" onClick={() => onChange([])}>Clear</button>}
        </div>
      )}
    </div>
  );
}

/** A dialog over the page: Escape, a click outside and the close button close it; focus goes in and returns. */
/** `closeLabel` is the name of the X button: a dialog whose footer has a Close button of its own names the X another way. */
export function Modal({ title, onClose, children, footer, width = 760, closeLabel = "Close" }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; width?: number; closeLabel?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    box.current?.focus();
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") close.current(); };
    document.addEventListener("keydown", key);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", key); document.body.style.overflow = prev; before?.focus?.(); };
  }, []);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" ref={box} tabIndex={-1} style={{ maxWidth: width }}>
        <header>
          <h2 className="min-w-0 text-base font-semibold">{title}</h2>
          <button className="iconbtn" onClick={onClose} aria-label={closeLabel}><X size={16} /></button>
        </header>
        <div className="modal-body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </div>
  );
}

export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;
export const Loading = ({ label = "Loading…" }: { label?: string }) => <div className="p-6 text-center text-muted">{label}</div>;
export const Tick = () => <Check size={12} />;
