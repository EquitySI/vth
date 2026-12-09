import { Fragment, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button, Checkbox } from "./controls";
import { Icon, type IconName } from "./icons";
import css from "./mobile.module.css";

// The pieces of the phone and tablet look: a labelled section, a grouped list of rows, a status dot with its word,
// the floating add button and search bar, and the sheet that is chosen from. A large page title is the Screen's own
// (`large`), the tab bar is the shell's. None of them is drawn on the PC.

export type DotTone = "success" | "warning" | "danger" | "info" | "muted";

/** A state as a dot and its word. A muted state is a ring, so the shape differs too. `bare` draws the dot alone: only
 * in a row whose text beside it already says the word. */
export function Dot({ tone, label, bare = false }: { tone: DotTone; label: ReactNode; bare?: boolean | undefined }) {
  return (
    <span className={css.status}>
      <span className={css.dot} data-tone={tone} aria-hidden="true" />
      {bare ? <span className={css.hidden}>{label}</span> : <span>{label}</span>}
    </span>
  );
}

/** A row's muted line of several things, a dot between them; each is translated on its own. */
export function Parts({ items, separator = " · " }: { items: readonly ReactNode[]; separator?: string }) {
  return (
    <>
      {items.filter(Boolean).map((item, at) => (
        <Fragment key={at}>
          {at > 0 ? separator : ""}
          <span>{item}</span>
        </Fragment>
      ))}
    </>
  );
}

/** A row's line of two marks side by side: a state and a badge. */
export function Inline({ children }: { children: ReactNode }) {
  return <span className={css.inline}>{children}</span>;
}

/** Our own mark of a bot: the first letter of its name. */
export function Monogram({ name }: { name: string }) {
  return (
    <span className={css.monogram} aria-hidden="true" translate="no">
      {Array.from(name.trim())[0]?.toUpperCase() ?? "?"}
    </span>
  );
}

export interface SectionProps {
  label: string;
  count?: number | undefined;
  /** At the end of the label: a way to the whole list. `context` finishes its name for a screen reader. */
  link?: { label: string; context?: string | undefined; onPress: () => void } | undefined;
  /** Beside the label: "Updated". */
  note?: ReactNode | undefined;
  headingLevel?: 2 | 3 | undefined;
  children: ReactNode;
}

export function Section({ label, count, link, note, headingLevel = 2, children }: SectionProps) {
  const Heading = headingLevel === 2 ? "h2" : "h3";
  return (
    <section className={css.section}>
      <div className={css.sectionHead}>
        <Heading className={css.sectionLabel}>{label}</Heading>
        {count === undefined ? null : <span className={css.count}>{count}</span>}
        {note}
        {link ? (
          <button type="button" className={css.sectionLink} onClick={link.onPress}>
            <span>{link.label}</span>
            {link.context ? (
              <>
                {" "}
                <span className={css.hidden}>{link.context}</span>
              </>
            ) : null}
          </button>
        ) : null}
      </div>
      {children}
    </section>
  );
}

/** A card of the grouped look for what is not a list: placeholders, a few lines, a bar. */
export function GroupCard({ children }: { children: ReactNode }) {
  return (
    <div className={css.card} data-group-card="">
      {children}
    </div>
  );
}

export interface GroupRow {
  id: string;
  /** The leading column: a status dot or a monogram. */
  lead?: ReactNode | undefined;
  /** One line, cut with an ellipsis. */
  title: string;
  mono?: boolean | undefined;
  /** One muted line. */
  second?: ReactNode | undefined;
  /** At most one more muted line. */
  meta?: ReactNode | undefined;
  /** The two muted lines may each take a second line, where cutting them would hide a fact. */
  wrap?: boolean | undefined;
  /** Under the row, outside its button: a line of figures. */
  below?: ReactNode | undefined;
  /** At the end: how long ago. */
  time?: string | undefined;
  /** At the end of a fact's row: its value. */
  value?: string | undefined;
  /** A control of its own at the end, outside the row's button. */
  action?: ReactNode | undefined;
  /** The whole row is the target. Its name is its own text, then `openLabel`. */
  onPress?: (() => void) | undefined;
  openLabel?: string | undefined;
  muted?: boolean | undefined;
  disabled?: boolean | undefined;
  /** The open one of a list beside its detail. */
  current?: boolean | undefined;
  /** In a list that is chosen from: the row is a choice, with a check mark on the chosen one. */
  checked?: boolean | undefined;
  /** In a list that several are picked from: a checkbox at the start, and the whole row ticks it. */
  pick?: { label: string; checked: boolean; disabled?: boolean | undefined; onChange: () => void } | undefined;
}

export function GroupList({ label, rows }: { label: string; rows: readonly GroupRow[] }) {
  return (
    <ul className={css.list} aria-label={label}>
      {rows.map((row) => {
        const choice = row.checked !== undefined;
        const content = (
          <>
            {row.pick ? (
              <span className={css.lead}>
                <Checkbox label={row.pick.label} hideLabel fillRow checked={row.pick.checked} disabled={row.pick.disabled} onChange={row.pick.onChange} />
              </span>
            ) : row.lead ? (
              <span className={css.lead}>{row.lead}</span>
            ) : null}
            <span className={css.text}>
              <span className={css.title} data-mono={row.mono || undefined} dir="auto">
                {row.title}
              </span>
              {row.second ? <span className={css.second}>{row.second}</span> : null}
              {row.meta ? <span className={css.meta}>{row.meta}</span> : null}
            </span>
            {row.value ? <span className={css.value}>{row.value}</span> : null}
            {row.time ? <span className={css.time}>{row.time}</span> : null}
            {choice ? (
              <span className={css.check}>{row.checked ? <Icon name="check" size={20} /> : null}</span>
            ) : row.onPress && !row.action ? (
              <span className={css.chevron}>
                <Icon name="chevronRight" size={16} />
              </span>
            ) : null}
          </>
        );
        return (
          <li key={row.id} className={css.item} data-lead={row.lead || row.pick ? "" : undefined} data-current={row.current || undefined} data-muted={row.muted || undefined} data-wrap={row.wrap || undefined}>
            <div className={css.line}>
              {row.onPress || row.disabled ? (
                <button
                  type="button"
                  className={css.row}
                  disabled={row.disabled}
                  aria-pressed={choice ? row.checked : undefined}
                  aria-current={row.current || undefined}
                  onClick={row.onPress}
                >
                  {content}
                  {row.openLabel ? <span className={css.hidden}>{`. ${row.openLabel}`}</span> : null}
                </button>
              ) : (
                <div className={css.row}>{content}</div>
              )}
              {row.action ? <span className={css.action}>{row.action}</span> : null}
            </div>
            {row.below ? <div className={css.below}>{row.below}</div> : null}
          </li>
        );
      })}
    </ul>
  );
}

export interface ChoiceField {
  id: string;
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  onChange: (value: string) => void;
}

/** A longer list of choices gets a search field. */
const LONG_CHOICE = 8;

/** The sheet of a list's filters and sort. One field: its choices, and a tap picks and closes. Several: a row for
 * each, which opens its choices; a tap there picks and goes back. */
export function ChoiceSheet({ title, fields, clear, onClose }: { title: string; fields: readonly ChoiceField[]; clear?: (() => void) | undefined; onClose: () => void }) {
  const single = fields.length === 1;
  const [open, setOpen] = useState<string | null>(single ? (fields[0]?.id ?? null) : null);
  const [query, setQuery] = useState("");
  const field = fields.find((item) => item.id === open);
  const leave = () => {
    setQuery("");
    setOpen(null);
  };
  if (!field) {
    return (
      <BottomSheet
        key="fields"
        title={title}
        onClose={onClose}
        done={onClose}
        footer={clear ? <Button variant="secondary" icon="close" label="Clear filters" onPress={clear} /> : undefined}
      >
        <GroupList
          label={title}
          rows={fields.map((item) => ({
            id: item.id,
            title: item.label,
            value: item.options.find((option) => option.value === item.value)?.label,
            onPress: () => setOpen(item.id),
          }))}
        />
      </BottomSheet>
    );
  }
  const wanted = query.trim().toLowerCase();
  const options = field.options.filter((option) => option.label.toLowerCase().includes(wanted));
  return (
    <BottomSheet
      key={field.id}
      title={field.label}
      onClose={onClose}
      back={single ? undefined : leave}
      done={single ? undefined : onClose}
      search={field.options.length > LONG_CHOICE ? { label: "Search", value: query, onChange: setQuery } : undefined}
    >
      <GroupList
        label={field.label}
        rows={options.map((option) => ({
          id: option.value,
          title: option.label,
          checked: option.value === field.value,
          onPress: () => {
            field.onChange(option.value);
            if (single) {
              onClose();
            } else {
              leave();
            }
          },
        }))}
      />
    </BottomSheet>
  );
}

/** The floating add button: only where the phone may create something. */
export function AddButton({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <button type="button" className={css.add} aria-label={label} title={label} aria-haspopup="dialog" onClick={onPress}>
      <Icon name="plus" size={24} />
    </button>
  );
}

export interface FloatingBarProps {
  search?: { label: string; value: string; onChange: (value: string) => void } | undefined;
  /** Left of the search: only where the screen has filters. */
  filter?: { label: string; on?: boolean | undefined; onPress: () => void } | undefined;
  add?: { label: string; onPress: () => void } | undefined;
}

/** A card held in a Screen's dock: what is picked and the button that acts on it. */
export function DockCard({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={css.dockCard} role="group" aria-label={label}>
      {children}
    </div>
  );
}

/** What floats above the tab bar: the filter button, the search pill and the add button. A Screen holds it as its
 * `dock`, so it stays in view while the list scrolls under it and the last row still scrolls clear. */
export function FloatingBar({ search, filter, add }: FloatingBarProps) {
  return (
    <div className={css.floating}>
      {filter ? (
        <button type="button" className={css.filter} aria-label={filter.label} title={filter.label} aria-haspopup="dialog" data-on={filter.on || undefined} onClick={filter.onPress}>
          <Icon name="sliders" size={22} />
        </button>
      ) : null}
      {search ? (
        <label className={css.search}>
          <Icon name="search" size={18} />
          <input type="search" className={css.searchInput} aria-label={search.label} placeholder={search.label} autoComplete="off" value={search.value} onChange={(event) => search.onChange(event.target.value)} />
        </label>
      ) : (
        <span className={css.gap} />
      )}
      {add ? <AddButton {...add} /> : null}
    </div>
  );
}

export interface BottomSheetProps {
  title: string;
  subtitle?: string | undefined;
  onClose: () => void;
  /** The step before, when there are steps. */
  back?: (() => void) | undefined;
  /** "Done", when there are steps; without it a round Close. */
  done?: (() => void) | undefined;
  /** For a long list. */
  search?: { label: string; value: string; onChange: (value: string) => void } | undefined;
  /** Held under what scrolls: the main button. */
  footer?: ReactNode | undefined;
  /** False while what it asked for is on its way. */
  dismissible?: boolean | undefined;
  children: ReactNode;
}

/** A sheet from the bottom to choose from. It takes the focus when it opens and closes on Escape or a press outside. */
export function BottomSheet({ title, subtitle, onClose, back, done, search, footer, dismissible = true, children }: BottomSheetProps) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const opener = document.activeElement;
    if (!ref.current?.contains(opener)) {
      ref.current?.focus();
    }
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) {
        opener.focus();
      }
    };
  }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && dismissible) {
        onClose();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose, dismissible]);
  return (
    <div className={css.scrim}>
      <div className={css.outside} role="presentation" onClick={dismissible ? onClose : undefined} />
      <div ref={ref} className={css.sheet} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <span className={css.grab} aria-hidden="true" />
        <div className={css.sheetHead}>
          <span className={css.sheetSide}>
            {back ? (
              <button type="button" className={css.round} aria-label="Back" onClick={back}>
                <Icon name="chevronLeft" size={20} />
              </button>
            ) : null}
          </span>
          <div className={css.sheetTitles}>
            <h2 id={titleId} className={css.sheetTitle}>
              {title}
            </h2>
            {subtitle ? <span className={css.sheetSubtitle}>{subtitle}</span> : null}
          </div>
          <span className={css.sheetSide} data-end>
            {done ? (
              <button type="button" className={css.done} onClick={done}>
                Done
              </button>
            ) : (
              <button type="button" className={css.round} aria-label="Close" disabled={!dismissible} onClick={onClose}>
                <Icon name="close" size={20} />
              </button>
            )}
          </span>
        </div>
        {search ? (
          <label className={css.sheetSearch}>
            <Icon name="search" size={18} />
            <input type="search" className={css.searchInput} aria-label={search.label} placeholder={search.label} autoComplete="off" value={search.value} onChange={(event) => search.onChange(event.target.value)} />
          </label>
        ) : null}
        <div className={css.sheetBody}>{children}</div>
        {footer ? <div className={css.sheetFoot}>{footer}</div> : null}
      </div>
    </div>
  );
}

/** A full-width button of the grouped look: a bot's Chat. */
export function WideButton({ label, context, icon, disabled, onPress }: { label: string; context?: string | undefined; icon: IconName; disabled?: boolean | undefined; onPress: () => void }) {
  return (
    <div className={css.wide}>
      <Button variant="primary" fill icon={icon} label={label} context={context} disabled={disabled} onPress={onPress} />
    </div>
  );
}
