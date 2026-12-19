import { useEffect, useRef, type ReactNode } from "react";
import { useT } from "../../i18n";
import { FilterChips } from "./chips";
import { Button } from "./controls";
import { useDevice } from "./device";
import css from "./listtoolbar.module.css";
import { Menu, type MenuGroup } from "./menu";
import { ToolbarSearch } from "./toolbarsearch";
import type { IconName } from "./icons";

// The bar above a list (UX-05, decision 6), 40 px: a search field (`/` focuses it), one Filter menu that adds removable
// chips, the result count, a Columns menu and a View menu for what is not a filter (a switch with its one-line hint).
// Below about 1280 px a Sort menu stands in for the column headers. When rows are selected, the selection bar takes the
// bar's place: "3 selected - Compare - Delete - Clear".

export interface FilterOption {
  value: string;
  label: string;
  /** At the end of the row: a short word that qualifies the option ("Example"). */
  hint?: string | undefined;
}

export interface FilterField {
  id: string;
  /** "Status": the group in the menu and the start of the chip, "Status: Failed". */
  label: string;
  /** More than one value can be on. */
  multi?: boolean | undefined;
  options: readonly FilterOption[];
  /** The values that are on. */
  values: readonly string[];
}

export interface ListFilters {
  fields: readonly FilterField[];
  /** A field's values changed: all that are now on. */
  onChange: (field: string, values: string[]) => void;
  onClear: () => void;
  /** A filter that came from a link and has no menu entry ("profile binance_spot"): a chip that can be removed. */
  linked?: readonly { id: string; label: string; onRemove: () => void }[] | undefined;
}

export interface ListColumns {
  items: readonly { id: string; label: string; /** Cannot be hidden: the name. */ locked?: boolean | undefined }[];
  /** The ids on show. */
  visible: readonly string[];
  /** Wanted but with no room at this width. */
  noRoom?: readonly string[] | undefined;
  onToggle: (id: string) => void;
  onReset: () => void;
}

export interface ListSwitch {
  id: string;
  label: string;
  /** One line: what it does. */
  hint?: string | undefined;
  checked: boolean;
  disabled?: boolean | undefined;
  onChange: (on: boolean) => void;
}

export interface ListSelection {
  count: number;
  /** "of 6": what the most is, or a note ("Pick two runs to compare."). */
  note?: string | undefined;
  actions: readonly { id: string; label: string; icon?: IconName | undefined; disabled?: boolean | undefined; danger?: boolean | undefined; onPress: () => void }[];
  onClear: () => void;
}

export interface ListToolbarProps {
  /** The bar's name. */
  label: string;
  /** At the start: a segmented control that switches the list's view (Library | Pool). */
  lead?: ReactNode;
  search?: { label: string; placeholder: string; value: string; onChange: (value: string) => void } | undefined;
  filters?: ListFilters | undefined;
  sort?: { value: string; options: readonly FilterOption[]; onChange: (value: string) => void } | undefined;
  /** "7 of 42". */
  count?: string | undefined;
  columns?: ListColumns | undefined;
  view?: readonly ListSwitch[] | undefined;
  selection?: ListSelection | undefined;
  /** At the end: an action of the list. */
  end?: ReactNode;
  /** The gallery draws a menu open. */
  open?: "filter" | "columns" | "view" | undefined;
}

const SEPARATOR = "\u001f";

function isTyping(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

export function ListToolbar(props: ListToolbarProps) {
  const { search, filters, sort, columns, view, selection } = props;
  const t = useT();
  const { platform } = useDevice();
  const root = useRef<HTMLDivElement>(null);

  // `/` goes to the search field, as long as the person is not typing somewhere.
  const searching = search !== undefined && selection === undefined;
  useEffect(() => {
    if (!searching) {
      return undefined;
    }
    const press = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey || isTyping(event.target)) {
        return;
      }
      const field = root.current?.querySelector<HTMLInputElement>('input[type="search"]');
      if (field) {
        event.preventDefault();
        field.focus();
        field.select();
      }
    };
    document.addEventListener("keydown", press);
    return () => document.removeEventListener("keydown", press);
  }, [searching]);

  if (selection) {
    return (
      <div className={css.root} ref={root}>
        <div className={css.bar} role="toolbar" aria-label={t("Selected rows")} data-selection>
          <span className={css.picked} aria-live="polite">{`${selection.count} selected`}</span>
          {selection.note ? <span className={css.note}>{selection.note}</span> : null}
          <span className={css.spacer} />
          {selection.actions.map((action) => (
            <Button key={action.id} label={action.label} icon={action.icon} size="sm" variant="secondary" disabled={action.disabled} onPress={action.onPress} />
          ))}
          <Button label="Clear" size="sm" variant="ghost" onPress={selection.onClear} context="selection" />
        </div>
      </div>
    );
  }

  const chips = filters
    ? [
        ...filters.fields.flatMap((field) =>
          field.values.map((value) => ({
            id: `${field.id}${SEPARATOR}${value}`,
            label: `${field.label}: ${field.options.find((option) => option.value === value)?.label ?? value}`,
          })),
        ),
        ...(filters.linked ?? []).map((link) => ({ id: `link${SEPARATOR}${link.id}`, label: link.label })),
      ]
    : [];

  const filterGroups: MenuGroup[] = filters
    ? filters.fields.map((field) => ({
        id: field.id,
        label: field.label,
        items: field.options.map((option) => ({ id: `${field.id}${SEPARATOR}${option.value}`, label: option.label, hint: option.hint, checked: field.values.includes(option.value) })),
      }))
    : [];

  const pickFilter = (id: string) => {
    const [fieldId = "", value = ""] = id.split(SEPARATOR);
    const field = filters?.fields.find((item) => item.id === fieldId);
    if (!field || !filters) {
      return;
    }
    const on = field.values.includes(value);
    if (field.multi) {
      filters.onChange(fieldId, on ? field.values.filter((item) => item !== value) : [...field.values, value]);
    } else {
      filters.onChange(fieldId, on ? [] : [value]);
    }
  };

  const removeChip = (id: string) => {
    const [fieldId = "", value = ""] = id.split(SEPARATOR);
    if (fieldId === "link") {
      filters?.linked?.find((link) => link.id === value)?.onRemove();
      return;
    }
    const field = filters?.fields.find((item) => item.id === fieldId);
    if (field && filters) {
      filters.onChange(fieldId, field.values.filter((item) => item !== value));
    }
  };

  const on = filters ? chips.length : 0;
  return (
    <div className={css.root} ref={root} data-platform={platform}>
      <div className={css.bar} role="toolbar" aria-label={props.label}>
        {props.lead}
        {search ? (
          <div className={css.search}>
            <ToolbarSearch label={search.label} placeholder={search.placeholder} value={search.value} onChange={search.onChange} />
          </div>
        ) : null}
        {filters ? <Menu label="Filter" icon="filter" groups={filterGroups} onPick={pickFilter} badge={on > 0 ? String(on) : undefined} defaultOpen={props.open === "filter"} /> : null}
        {sort ? (
          <span className={css.sort}>
            <Menu
              label="Sort"
              text={`Sort: ${sort.options.find((option) => option.value === sort.value)?.label ?? ""}`}
              icon="arrowDown"
              look="ghost"
              groups={[{ id: "sort", items: sort.options.map((option) => ({ id: option.value, label: option.label, checked: option.value === sort.value })) }]}
              onPick={sort.onChange}
            />
          </span>
        ) : null}
        <span className={css.spacer} />
        {props.count ? <span className={css.count} aria-live="polite">{props.count}</span> : null}
        {columns ? (
          <Menu
            label="Columns"
            icon="grid"
            look="ghost"
            align="end"
            defaultOpen={props.open === "columns"}
            groups={[
              {
                id: "columns",
                items: columns.items.map((item) => ({
                  id: item.id,
                  label: item.label,
                  checked: columns.visible.includes(item.id),
                  disabled: item.locked,
                  hint: columns.noRoom?.includes(item.id) ? "No room" : undefined,
                })),
              },
              { id: "reset", items: [{ id: "reset", label: "Show the usual columns", icon: "refresh" }] },
            ]}
            onPick={(id) => (id === "reset" ? columns.onReset() : columns.onToggle(id))}
          />
        ) : null}
        {view && view.length > 0 ? (
          <Menu
            label="View"
            icon="sliders"
            look="ghost"
            align="end"
            defaultOpen={props.open === "view"}
            groups={[{ id: "view", items: view.map((item) => ({ id: item.id, label: item.label, detail: item.hint, checked: item.checked, disabled: item.disabled })) }]}
            onPick={(id) => {
              const item = view.find((entry) => entry.id === id);
              item?.onChange(!item.checked);
            }}
          />
        ) : null}
        {props.end}
      </div>
      {chips.length > 0 && filters ? (
        <div className={css.chips}>
          <FilterChips label={t("Filters on")} chips={chips} onRemove={removeChip} onClear={filters.onClear} clearLabel="Clear filters" />
        </div>
      ) : null}
    </div>
  );
}
