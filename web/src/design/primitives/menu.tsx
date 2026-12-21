import { useCallback, useEffect, useEffectEvent, useId, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { breakpoint } from "../tokens/tokens";
import { useT, type Translate } from "../../i18n";
import { useBusy, useSlowTitle } from "./busy";
import { useDevice, useViewportWidth } from "./device";
import { Icon, type IconName } from "./icons";
import { returnFocus, useLayer } from "./layers";
import { Spinner } from "./spinner";
import css from "./menu.module.css";
import chipCss from "./statuschip.module.css";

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
  /** At the end of the row: a state chip (a worker's state in "Run on"), its word always written. */
  chip?: { label: string; tone: "success" | "danger" | "warning" | "info" | "muted"; icon: IconName } | undefined;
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

function sameStyle(a: CSSProperties, b: CSSProperties): boolean {
  const keys = Object.keys(b) as (keyof CSSProperties)[];
  return keys.length === Object.keys(a).length && keys.every((key) => a[key] === b[key]);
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
      const next: CSSProperties = {
        ...(up ? { bottom: window.innerHeight - rect.top + gap } : { top: rect.bottom + gap }),
        left: Math.max(edge, Math.min(left, window.innerWidth - width - edge)),
        minWidth: rect.width,
        maxHeight: Math.max(120, up ? above : below),
      };
      // A scroll anywhere (the list itself too) calls this: render only when the place moved.
      setStyle((was) => (sameStyle(was, next) ? was : next));
    };
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, anchor, side, align, sheet]);
  // The latest `close`, so a host that makes a new one on every render does not make the listener come and go with it.
  const closeNow = useEffectEvent(close);
  // Escape closes it and the focus goes back to its trigger (the one rule of every layer, layers.ts).
  useLayer(open, {
    onEscape: () => {
      close();
      anchor?.focus();
    },
  });
  useEffect(() => {
    if (!open) {
      return;
    }
    const outside = (event: Event) => {
      const target = event.target as Node;
      if (!popup.current?.contains(target) && !anchor?.contains(target)) {
        closeNow();
        returnFocus(anchor);
      }
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open, anchor]);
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

/** The option a typed letter leads to: the next one after `active` whose label starts with it, wrapping round. */
export function typeahead(labels: readonly string[], usable: readonly number[], active: number, key: string): number | undefined {
  if (key.length !== 1 || key === " ") {
    return undefined;
  }
  const letter = key.toLowerCase();
  return [...usable.filter((index) => index > active), ...usable].find((index) => labels[index]?.toLowerCase().startsWith(letter));
}

export interface SelectProps {
  label: string;
  value: string;
  options: Option[];
  /** A promise it returns, or the reads the pick starts (the area loads again), keep the control busy until the answer arrives. */
  onChange: (value: string) => unknown;
  /** The pick is on its way: a spinner replaces the arrow, and the control takes no press. */
  busy?: boolean | undefined;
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
  /** The options' names are somebody's own and may be any length (a plugin's): a label shows two lines and the rest is cut; the
   * whole label stays the option's name. The field is as wide as a popover, not as the page. */
  fit?: boolean | undefined;
}

export function Select(props: SelectProps) {
  const t = useT();
  const { label, value, options, onChange, hint, error, disabled, inline, placeholder, defaultOpen, search: outside, bare, look, fit } = props;
  const { busy: waiting, slow, press } = useBusy({ key: `select:${label}`, supersede: true });
  const working = Boolean(props.busy) || waiting;
  const slowTitle = useSlowTitle(working && slow);
  // Only a drawn-busy select (the gallery) takes no press: a select that waits for an answer can pick another option.
  const blocked = Boolean(props.busy);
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
    if (disabled || blocked) {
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
      press(() => onChange(option.value), option.value);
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
      // From the search box the focus is inside the popup, at the end of the page: hand it back to the trigger, and
      // the Tab goes on from there.
      trigger?.focus();
      close();
    } else if (!searchable) {
      const next = typeahead(shown.map((option) => option.label), usable, active, event.key);
      if (next !== undefined) {
        setActive(next);
      }
    }
  };
  const describedBy = [error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ") || undefined;
  const activeId = open && active >= 0 && shown[active] ? `${id}-option-${active}` : undefined;
  const list = (
    <div id={`${id}-list`} className={css.list} role="listbox" aria-labelledby={`${id}-label`} data-fit={fit || undefined} translate={fit ? "no" : undefined}>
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
            {option.chip ? (
              <span className={css.itemChip}>
                <span className={chipCss.chip} data-tone={option.chip.tone}>
                  <Icon name={option.chip.icon} size={14} />
                  <span className={chipCss.word}>{option.chip.label}</span>
                </span>
              </span>
            ) : null}
            {option.value === value ? <Icon name="check" size={14} /> : null}
          </div>
        </div>
      ))}
    </div>
  );
  return (
    <div className={css.field} data-inline={inline || undefined} data-fit={fit || undefined}>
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
        title={slowTitle}
        aria-busy={working || undefined}
        aria-disabled={blocked || undefined}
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
        {working ? <Spinner /> : <Icon name="chevronDown" size={14} />}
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
  /** Struck through: a version that was withdrawn. The hint says why, in words. */
  struck?: boolean | undefined;
  /** This item was picked and its action is on its way: a spinner replaces its icon. */
  busy?: boolean | undefined;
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
  /** A promise it returns, or the reads the pick starts, keep the trigger busy until the answer arrives. */
  onPick: (id: string) => unknown;
  /** An action of the menu is on its way: a spinner replaces the trigger's icon (or its arrow), and the trigger takes no press. */
  busy?: boolean | undefined;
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
  /** -1 takes the trigger out of the tab order: a row's menu is reached from the row (a table is one tab stop). */
  tab?: 0 | -1 | undefined;
}

/** The name of a trigger that shows `text` in place of its label. A name must hold what is drawn on the button: the
 * label when it says the text ("Halt an account" for "Halt"), the text when it says the label ("Sort: Name, A to Z"),
 * else both ("20 per page, Rows per page"). */
function nameOf(t: Translate, label: string, text: string, badge: string | undefined): string {
  const low = { label: label.toLowerCase(), text: text.toLowerCase() };
  const said = low.label.includes(low.text) ? t(label) : low.text.includes(low.label) ? t(text) : `${t(text)}, ${t(label)}`;
  return badge ? `${said}, ${t(badge)}` : said;
}

export function Menu(props: MenuProps) {
  const t = useT();
  const { label, groups, onPick, text, icon, iconOnly, look = "button", header, side = "bottom", align = "start", badge, disabled } = props;
  const { platform } = useDevice();
  const { busy: waiting, slow, press } = useBusy({ key: `menu:${label}`, kind: "write", supersede: true });
  const working = Boolean(props.busy) || waiting;
  const slowTitle = useSlowTitle(working && slow);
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
    if (item.disabled || item.busy) {
      return;
    }
    back();
    press(() => onPick(item.id), item.id);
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
      // The items sit at the end of the page: Tab goes on from the trigger, not from there.
      trigger?.focus();
      close();
    } else {
      const next = typeahead(items.map((item) => item.label), usable, active, event.key);
      if (next !== undefined) {
        setActive(next);
      }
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
        aria-label={iconOnly ? (badge ? `${t(label)}, ${t(badge)}` : label) : text ? nameOf(t, label, text, badge) : undefined}
        title={slowTitle ?? (iconOnly ? label : undefined)}
        disabled={disabled}
        aria-busy={working || undefined}
        aria-disabled={Boolean(props.busy) || undefined}
        tabIndex={props.tab}
        onClick={() => {
          if (props.busy) {
            return;
          }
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
        {working && icon ? <Spinner /> : icon ? <Icon name={icon} size={look === "tab" ? 24 : 16} /> : null}
        {iconOnly ? null : <span className={css.triggerText}>{text ?? label}</span>}
        {/* The space keeps the badge a word of its own in the button's name. */}
        {badge ? " " : null}
        {badge ? <span className={css.badge}>{badge}</span> : null}
        {iconOnly || look === "tab" ? null : working && !icon ? <Spinner /> : <Icon name={side === "top" ? "chevronUp" : "chevronDown"} size={14} />}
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
                        aria-disabled={item.disabled || item.busy || undefined}
                        aria-busy={item.busy || undefined}
                        data-active={at === active || undefined}
                        data-danger={item.danger || undefined}
                        tabIndex={at === active ? 0 : -1}
                        onClick={() => pick(item)}
                        onKeyDown={onKey}
                        onPointerMove={() => (item.disabled ? undefined : setActive(at))}
                      >
                        {item.busy ? <Spinner /> : item.icon ? <Icon name={item.icon} size={14} /> : null}
                        <span className={css.itemText}>
                          <span className={css.itemLabel} data-struck={item.struck || undefined}>
                            {item.label}
                          </span>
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
