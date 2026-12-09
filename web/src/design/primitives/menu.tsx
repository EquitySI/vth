import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { breakpoint } from "../tokens/tokens";
import { useT } from "../../i18n";
import { useDevice, useViewportWidth } from "./device";
import { Icon, type IconName } from "./icons";
import css from "./menu.module.css";

// Every dropdown of the app has one look and one behaviour, from this file: Select (pick a value), Menu (pick an
// action) and the popup under both. On a phone the popup is a sheet from the bottom edge.

export interface Option {
  value: string;
  label: string;
  /** A second line under the label; disabled options keep their label and say why here. */
  detail?: string | undefined;
  disabled?: boolean | undefined;
  /** Options with the same group sit together under it as a heading. */
  group?: string | undefined;
  /** At the end of the row: how long ago, a short state. */
  hint?: string | undefined;
}

/** A search the caller runs (over more than the labels, or on the server): the Select shows what it is given. */
export interface SelectSearch {
  /** What the box holds; the caller keeps it, and gets "" when the list closes. */
  query: string;
  onQuery: (query: string) => void;
  /** A line under the box: how to search, or how much was found. */
  note?: string | undefined;
  /** What the list says when it has no option: searching, nothing found, the search failed. */
  empty?: string | undefined;
}

/** Closes on a press outside, and places the popup beside its trigger, inside the window. */
export function usePopup(open: boolean, close: () => void, anchor: HTMLElement | null, side: "top" | "bottom", align: "start" | "end", asSheet = false) {
  const popup = useRef<HTMLDivElement>(null);
  const sheet = useViewportWidth() < breakpoint.phone || asSheet;
  const [style, setStyle] = useState<CSSProperties>({});
  useLayoutEffect(() => {
    if (!open || !anchor || sheet) {
      return;
    }
    const place = () => {
      const rect = anchor.getBoundingClientRect();
      const box = popup.current;
      if (!box) {
        return;
      }
      const gap = 4;
      const edge = 8;
      const below = window.innerHeight - rect.bottom - gap - edge;
      const above = rect.top - gap - edge;
      const up = side === "top" ? above > 120 || above > below : below < Math.min(box.scrollHeight, 240) && above > below;
      const width = Math.max(box.offsetWidth, rect.width);
      const left = align === "end" ? rect.right - width : rect.left;
      setStyle({
        ...(up ? { bottom: window.innerHeight - rect.top + gap } : { top: rect.bottom + gap }),
        left: Math.max(edge, Math.min(left, window.innerWidth - width - edge)),
        minWidth: rect.width,
        maxHeight: Math.max(120, up ? above : below),
      });
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, anchor, side, align, sheet]);
  useEffect(() => {
    if (!open) {
      return;
    }
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!popup.current?.contains(target) && !anchor?.contains(target)) {
        close();
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open, close, anchor]);
  return { popup, style: sheet ? {} : style, sheet };
}

export function Portal({ anchor, children }: { anchor: HTMLElement | null; children: ReactNode }) {
  // Inside a dialog the popup stays inside it, so the dialog's own focus and reading order still hold it.
  return anchor ? createPortal(children, anchor.closest('[role="dialog"]') ?? document.body) : null;
}

function step(from: number, by: number, usable: readonly number[]): number {
  if (usable.length === 0) {
    return -1;
  }
  const at = usable.indexOf(from);
  if (at === -1) {
    return by > 0 ? (usable[0] as number) : (usable[usable.length - 1] as number);
  }
  return usable[(at + by + usable.length) % usable.length] as number;
}

export interface SelectProps {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  hint?: string | undefined;
  error?: string | undefined;
  disabled?: boolean | undefined;
  /** In a toolbar: one line, with the label inside the control. */
  inline?: boolean | undefined;
  /** A search box at the top of the list, for long lists (chat sessions, symbols). */
  searchable?: boolean | undefined;
  /** What the control shows when the value is none of the options. */
  placeholder?: string | undefined;
  /** Open at first: the gallery draws the open list with it. */
  defaultOpen?: boolean | undefined;
  /** The caller searches: a search box, `options` is what was found and the list is not filtered here. */
  search?: SelectSearch | undefined;
  /** No visible label: the control shows its value alone (a header, a composer). The label stays its name. */
  bare?: boolean | undefined;
  /** ghost: no border until it is pointed at, as a Menu's. */
  look?: "button" | "ghost" | undefined;
}

export function Select(props: SelectProps) {
  const t = useT();
  const { label, value, options, onChange, hint, error, disabled, inline, placeholder, defaultOpen, search: outside, bare, look } = props;
  const searchable = props.searchable || outside !== undefined;
  const { platform } = useDevice();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const search = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const [typed, setTyped] = useState("");
  const query = outside ? outside.query : typed;
  const onOutsideQuery = useRef(outside?.onQuery);
  useEffect(() => {
    onOutsideQuery.current = outside?.onQuery;
  });
  const selected = options.find((option) => option.value === value);
  const words = outside ? "" : query.trim().toLowerCase();
  // The words typed may be the ones shown, in the chosen language, or the English ones.
  const shown = words ? options.filter((option) => `${option.label} ${t(option.label)} ${option.detail ?? ""}`.toLowerCase().includes(words)) : options;
  const usable = shown.flatMap((option, index) => (option.disabled ? [] : [index]));
  const selectedAt = shown.findIndex((option) => option.value === value);
  const [active, setActive] = useState(selectedAt);
  const close = useCallback(() => {
    setOpen(false);
    setTyped("");
    onOutsideQuery.current?.("");
  }, []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start");
  const show = () => {
    if (disabled) {
      return;
    }
    setActive(selectedAt === -1 ? (usable[0] ?? -1) : selectedAt);
    setOpen(true);
  };
  const pick = (option: Option | undefined) => {
    if (!option || option.disabled) {
      return;
    }
    close();
    trigger?.focus();
    if (option.value !== value) {
      onChange(option.value);
    }
  };
  useEffect(() => {
    if (open && searchable) {
      search.current?.focus();
    }
  }, [open, searchable]);
  useEffect(() => {
    if (open && active >= 0) {
      document.getElementById(`${id}-option-${active}`)?.scrollIntoView?.({ block: "nearest" });
    }
  }, [open, active, id]);
  const onKey = (event: KeyboardEvent) => {
    if (!open) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        show();
      }
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setActive((at) => step(at, event.key === "ArrowDown" ? 1 : -1, usable));
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      setActive((event.key === "Home" ? usable[0] : usable[usable.length - 1]) ?? -1);
    } else if (event.key === "Enter" || (event.key === " " && !searchable)) {
      event.preventDefault();
      pick(shown[active]);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
      trigger?.focus();
    } else if (event.key === "Tab") {
      close();
    } else if (!searchable && event.key.length === 1) {
      const letter = event.key.toLowerCase();
      const next = [...usable.filter((index) => index > active), ...usable].find((index) => shown[index]?.label.toLowerCase().startsWith(letter));
      if (next !== undefined) {
        setActive(next);
      }
    }
  };
  const describedBy = [error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ") || undefined;
  const activeId = open && active >= 0 && shown[active] ? `${id}-option-${active}` : undefined;
  const list = (
    <div id={`${id}-list`} className={css.list} role="listbox" aria-labelledby={`${id}-label`}>
      {shown.length === 0 ? (
        <div className={css.item} role="option" aria-selected="false" aria-disabled="true" tabIndex={-1}>
          <span className={css.itemText}>{outside?.empty ?? "No match"}</span>
        </div>
      ) : null}
      {shown.map((option, index) => (
        <div key={option.value} role="presentation">
          {option.group && option.group !== shown[index - 1]?.group ? (
            <div className={css.groupLabel} role="presentation">
              {option.group}
            </div>
          ) : null}
          <div
            id={`${id}-option-${index}`}
            className={css.item}
            role="option"
            aria-selected={option.value === value}
            aria-disabled={option.disabled || undefined}
            data-value={option.value}
            data-active={index === active || undefined}
            tabIndex={index === active ? 0 : -1}
            onClick={() => pick(option)}
            onKeyDown={onKey}
            onPointerMove={() => (option.disabled ? undefined : setActive(index))}
          >
            <span className={css.itemText}>
              <span className={css.itemLabel}>{option.label}</span>
              {option.detail ? <span className={css.itemDetail}>{option.detail}</span> : null}
            </span>
            {option.hint ? <span className={css.itemHint}>{option.hint}</span> : null}
            {option.value === value ? <Icon name="check" size={14} /> : null}
          </div>
        </div>
      ))}
    </div>
  );
  return (
    <div className={css.field} data-inline={inline || undefined}>
      {inline ? null : (
        <label id={`${id}-label`} className={bare ? css.hidden : css.label} htmlFor={id}>
          {label}
        </label>
      )}
      <button
        ref={setTrigger}
        id={id}
        type="button"
        className={css.control}
        role={searchable ? undefined : "combobox"}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? `${id}-list` : undefined}
        aria-activedescendant={searchable ? undefined : activeId}
        aria-labelledby={searchable ? `${id}-label ${id}-value` : `${id}-label`}
        aria-describedby={describedBy}
        aria-invalid={searchable ? undefined : error ? true : undefined}
        data-invalid={error ? true : undefined}
        data-value={value}
        data-look={look}
        data-touch={platform === "app" || undefined}
        disabled={disabled}
        onClick={() => (open ? close() : show())}
        onKeyDown={onKey}
      >
        {inline ? (
          <span id={`${id}-label`} className={css.prefix}>
            {label}
          </span>
        ) : null}
        {/* The space keeps the label and the value two words in the button's text. */}
        {inline ? " " : null}
        <span id={`${id}-value`} className={css.value}>
          {selected?.label ?? placeholder ?? ""}
        </span>
        <Icon name="chevronDown" size={14} />
      </button>
      {error ? (
        <span id={`${id}-error`} className={css.error}>
          <Icon name="alert" size={14} />
          <span>{error}</span>
        </span>
      ) : null}
      {hint ? (
        <span id={`${id}-hint`} className={css.hint}>
          {hint}
        </span>
      ) : null}
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={css.scrim} aria-hidden="true" /> : null}
          <div ref={popup} className={css.popup} style={style} data-sheet={sheet || undefined} data-platform={platform}>
            {sheet ? <div className={css.sheetTitle}>{label}</div> : null}
            {searchable ? (
              <div className={css.search}>
                <Icon name="search" size={14} />
                <input
                  ref={search}
                  className={css.searchInput}
                  role="combobox"
                  aria-expanded="true"
                  aria-controls={`${id}-list`}
                  aria-activedescendant={activeId}
                  aria-label={`Search ${label}`}
                  placeholder="Search"
                  value={query}
                  onChange={(event) => {
                    (outside?.onQuery ?? setTyped)(event.target.value);
                    setActive(0);
                  }}
                  onKeyDown={onKey}
                />
              </div>
            ) : null}
            {outside?.note ? (
              <div className={css.note} role="status">
                {outside.note}
              </div>
            ) : null}
            {list}
          </div>
        </Portal>
      ) : null}
    </div>
  );
}

export interface MenuItem {
  id: string;
  label: string;
  icon?: IconName | undefined;
  detail?: string | undefined;
  /** At the end of the row: a shortcut or the current value. */
  hint?: string | undefined;
  /** A choice that is on or off; leave out for a plain action. */
  checked?: boolean | undefined;
  disabled?: boolean | undefined;
  danger?: boolean | undefined;
}

export interface MenuGroup {
  id: string;
  label?: string | undefined;
  items: MenuItem[];
}

export interface MenuProps {
  /** The trigger's accessible name, and what it shows unless `text` says otherwise. */
  label: string;
  groups: MenuGroup[];
  onPick: (id: string) => void;
  text?: string | undefined;
  icon?: IconName | undefined;
  iconOnly?: boolean | undefined;
  /** button: bordered; ghost: no border; row: a full-width row of the sidebar; danger: stops something;
   * tab: an icon over its label, in the app's navigation. */
  look?: "button" | "ghost" | "row" | "danger" | "tab" | undefined;
  /** A muted line at the top of the popup: where you are signed in, which PC. */
  header?: string | undefined;
  side?: "top" | "bottom" | undefined;
  align?: "start" | "end" | undefined;
  /** A short count on the trigger. */
  badge?: string | undefined;
  disabled?: boolean | undefined;
  defaultOpen?: boolean | undefined;
}

export function Menu(props: MenuProps) {
  const t = useT();
  const { label, groups, onPick, text, icon, iconOnly, look = "button", header, side = "bottom", align = "start", badge, disabled } = props;
  const { platform } = useDevice();
  const id = useId();
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const [open, setOpen] = useState(Boolean(props.defaultOpen));
  const items = groups.flatMap((group) => group.items);
  const positions = new Map(items.map((item, at) => [item.id, at]));
  const usable = items.flatMap((item, index) => (item.disabled ? [] : [index]));
  const [active, setActive] = useState(usable[0] ?? -1);
  const close = useCallback(() => setOpen(false), []);
  // The app's Menu is a sheet at every width of the app, with a title of its own.
  const appMenu = platform === "app" && look === "tab";
  const { popup, style, sheet } = usePopup(open, close, trigger, side, align, appMenu);
  const back = () => {
    close();
    trigger?.focus();
  };
  useEffect(() => {
    if (open && !props.defaultOpen) {
      document.getElementById(`${id}-item-${active}`)?.focus();
    }
  }, [open, active, id, props.defaultOpen]);
  const pick = (item: MenuItem) => {
    if (item.disabled) {
      return;
    }
    back();
    onPick(item.id);
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setActive((at) => step(at, event.key === "ArrowDown" ? 1 : -1, usable));
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      setActive((event.key === "Home" ? usable[0] : usable[usable.length - 1]) ?? -1);
    } else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      back();
    } else if (event.key === "Tab") {
      close();
    }
  };
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.trigger}
        data-look={look}
        data-icon-only={iconOnly || undefined}
        data-touch={platform === "app" || undefined}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? `${id}-menu` : undefined}
        aria-label={iconOnly || text ? (badge ? `${t(label)}, ${t(badge)}` : label) : undefined}
        title={iconOnly ? label : undefined}
        disabled={disabled}
        onClick={() => {
          setActive(usable[0] ?? -1);
          setOpen((was) => !was);
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            setActive((event.key === "ArrowDown" ? usable[0] : usable[usable.length - 1]) ?? -1);
            setOpen(true);
          } else if (event.key === "Escape" && open) {
            event.stopPropagation();
            close();
          }
        }}
      >
        {icon ? <Icon name={icon} size={look === "tab" ? 24 : 16} /> : null}
        {iconOnly ? null : <span className={css.triggerText}>{text ?? label}</span>}
        {/* The space keeps the badge a word of its own in the button's name. */}
        {badge ? " " : null}
        {badge ? <span className={css.badge}>{badge}</span> : null}
        {iconOnly || look === "tab" ? null : <Icon name={side === "top" ? "chevronUp" : "chevronDown"} size={14} />}
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={css.scrim} aria-hidden="true" /> : null}
          <div ref={popup} className={css.popup} style={style} data-sheet={sheet || undefined} data-platform={platform} data-menu>
            {sheet && platform === "app" ? (
              <div className={css.sheetTitle} aria-hidden="true">
                {label}
              </div>
            ) : null}
            {header ? <div className={css.header}>{header}</div> : null}
            <div id={`${id}-menu`} className={css.list} role="menu" aria-label={label}>
              {groups.map((group) => (
                <div key={group.id} className={css.group} role="group" aria-label={group.label ?? label}>
                  {group.label ? (
                    <div className={css.groupLabel} role="presentation">
                      {group.label}
                    </div>
                  ) : null}
                  {group.items.map((item) => {
                    const at = positions.get(item.id) ?? 0;
                    return (
                      <button
                        key={item.id}
                        id={`${id}-item-${at}`}
                        type="button"
                        className={css.item}
                        role={item.checked === undefined ? "menuitem" : "menuitemcheckbox"}
                        aria-checked={item.checked}
                        aria-disabled={item.disabled || undefined}
                        data-active={at === active || undefined}
                        data-danger={item.danger || undefined}
                        tabIndex={at === active ? 0 : -1}
                        onClick={() => pick(item)}
                        onKeyDown={onKey}
                        onPointerMove={() => (item.disabled ? undefined : setActive(at))}
                      >
                        {item.icon ? <Icon name={item.icon} size={14} /> : null}
                        <span className={css.itemText}>
                          <span className={css.itemLabel}>{item.label}</span>
                          {item.detail ? <span className={css.itemDetail}>{item.detail}</span> : null}
                        </span>
                        {item.hint ? <span className={css.itemHint}>{item.hint}</span> : null}
                        {item.checked ? <Icon name="check" size={14} /> : null}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>
        </Portal>
      ) : null}
    </>
  );
}
