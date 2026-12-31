import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Icon, type IconName } from "./icons";
import css from "./reorderlist.module.css";

// A list a person puts in order, on a phone or a tablet: every row has a handle to drag and two buttons to move it by one,
// so the order can be changed without dragging (WCAG 2.5.7). The caller keeps the order; the row that moves stays under the
// finger and the others make room at once.

export interface ReorderItem {
  id: string;
  label: string;
  icon?: IconName | undefined;
  /** The page of this row is the open one. */
  current?: boolean | undefined;
}

export interface ReorderListProps {
  label: string;
  items: readonly ReorderItem[];
  /** The new order, as ids. */
  onOrder: (ids: string[]) => void;
  /** Pressing a row's name opens it. Left out: the name is only a name. */
  onOpen?: ((id: string) => void) | undefined;
  /** Two parts: the first `at` rows are under `above`, the rest under `below`. `below` is drawn only when a row is under it. */
  split?: { at: number; above: string; below: string } | undefined;
}

/** `ids` with the one at `from` put at `to`. */
export function movedIn<T>(ids: readonly T[], from: number, to: number): T[] {
  const next = [...ids];
  const [taken] = next.splice(from, 1);
  if (taken !== undefined) {
    next.splice(to, 0, taken);
  }
  return next;
}

interface Drag {
  id: string;
  /** From the top of the row to where the finger holds it. */
  grab: number;
  y: number;
}

export function ReorderList({ label, items, onOrder, onOpen, split }: ReorderListProps) {
  const t = useT();
  const list = useRef<HTMLUListElement>(null);
  const [holding, setHolding] = useState<string | null>(null);
  const drag = useRef<Drag | null>(null);
  const [said, setSaid] = useState("");
  // The button that moved a row keeps the focus after the row has moved, or its twin does when the row met the end.
  const refocus = useRef<{ id: string; way: "up" | "down" } | null>(null);

  const rowOf = (id: string) => [...(list.current?.querySelectorAll<HTMLElement>("li[data-row]") ?? [])].find((row) => row.dataset["row"] === id);

  const put = (id: string, to: number) => {
    const from = items.findIndex((item) => item.id === id);
    const at = Math.min(items.length - 1, Math.max(0, to));
    if (from === -1 || from === at) {
      return;
    }
    onOrder(movedIn(items.map((item) => item.id), from, at));
    const part = split ? (at < split.at ? split.above : split.below) : null;
    const place = [items[from]?.label ?? "", String(at + 1), String(items.length)];
    setSaid(t(part ? `{}: {n} of {n}, ${part}` : "{}: {n} of {n}", ...place));
  };

  /** The dragged row's own shift, so it stays under the finger whatever place it has in the list by now. */
  const follow = () => {
    const held = drag.current;
    const row = held ? rowOf(held.id) : undefined;
    if (held && row) {
      row.style.transform = "";
      row.style.transform = `translateY(${held.y - held.grab - row.getBoundingClientRect().top}px)`;
    }
  };

  const latest = useRef({ put, follow });
  useLayoutEffect(() => {
    latest.current = { put, follow };
    follow();
    const back = refocus.current;
    if (back) {
      refocus.current = null;
      const row = rowOf(back.id);
      const button = (way: string) => row?.querySelector<HTMLButtonElement>(`button[data-way="${way}"]:not(:disabled)`);
      (button(back.way) ?? button(back.way === "up" ? "down" : "up"))?.focus();
    }
  });

  // The row is moved in the page while it is held, which would end a pointer capture: the window is listened to instead.
  useEffect(() => {
    if (holding === null) {
      return undefined;
    }
    const move = (event: PointerEvent) => {
      const held = drag.current;
      if (!held) {
        return;
      }
      held.y = event.clientY;
      const rows = [...(list.current?.querySelectorAll<HTMLElement>("li[data-row]") ?? [])];
      const over = rows.findIndex((row) => {
        const box = row.getBoundingClientRect();
        return row.dataset["row"] !== held.id && event.clientY >= box.top && event.clientY < box.bottom;
      });
      if (over !== -1) {
        latest.current.put(held.id, over);
      }
      latest.current.follow();
    };
    const end = () => {
      const row = drag.current ? rowOf(drag.current.id) : undefined;
      if (row) {
        row.style.transform = "";
      }
      drag.current = null;
      setHolding(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
    window.addEventListener("pointercancel", end);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      window.removeEventListener("pointercancel", end);
    };
  }, [holding]);

  const hold = (event: ReactPointerEvent<HTMLElement>, id: string) => {
    const row = rowOf(id);
    if (!row || event.button !== 0) {
      return;
    }
    event.preventDefault();
    drag.current = { id, grab: event.clientY - row.getBoundingClientRect().top, y: event.clientY };
    setHolding(id);
  };

  const step = (id: string, way: "up" | "down", at: number) => {
    refocus.current = { id, way };
    put(id, way === "up" ? at - 1 : at + 1);
  };

  const row = (item: ReorderItem, at: number): ReactNode => {
    const name = (
      <>
        {item.icon ? <Icon name={item.icon} size={22} /> : null}
        <span className={css.name}>{item.label}</span>
      </>
    );
    return (
      <li key={item.id} className={css.row} data-row={item.id} data-held={holding === item.id || undefined}>
        {onOpen ? (
          <button type="button" className={css.open} aria-current={item.current ? "page" : undefined} onClick={() => onOpen(item.id)}>
            {name}
          </button>
        ) : (
          <span className={css.open}>{name}</span>
        )}
        <button type="button" className={css.move} data-way="up" aria-label={t("Move {} up", item.label)} disabled={at === 0} onClick={() => step(item.id, "up", at)}>
          <Icon name="chevronUp" size={20} />
        </button>
        <button type="button" className={css.move} data-way="down" aria-label={t("Move {} down", item.label)} disabled={at === items.length - 1} onClick={() => step(item.id, "down", at)}>
          <Icon name="chevronDown" size={20} />
        </button>
        {/* For a finger or a mouse only: the two buttons do the same for everyone else. */}
        <span className={css.handle} data-handle="" aria-hidden="true" onPointerDown={(event) => hold(event, item.id)}>
          <Icon name="menu" size={20} />
        </span>
      </li>
    );
  };

  const caption = (text: string) => (
    <li key={text} className={css.caption}>
      {text}
    </li>
  );
  const rows = items.map(row);
  return (
    <>
      <ul ref={list} className={css.list} aria-label={label}>
        {split ? [caption(split.above), ...rows.slice(0, split.at), ...(rows.length > split.at ? [caption(split.below)] : []), ...rows.slice(split.at)] : rows}
      </ul>
      <span className={css.said} role="status">
        {said}
      </span>
    </>
  );
}
