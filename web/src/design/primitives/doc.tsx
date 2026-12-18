import { useCallback, useEffect, useEffectEvent, useId, useRef, useState, type ReactNode } from "react";
import { useT } from "../../i18n";
import { useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import { NavLink } from "./navlink";
import { Button } from "./controls";
import { Portal, usePopup } from "./menu";
import menu from "./menu.module.css";
import { Code } from "./text";
import css from "./doc.module.css";

// A document to read: lessons with a contents column, a long text with headings, paragraphs, lists, code, callouts
// and tables, a rail of its headings, a glossary of terms that open in place, and a search that marks its matches.
// The words of a lesson are the course's own text (it is chosen by language, so it is never translated again);
// the words around it (a button, a label) are the app's.

/** Move to an element of the page by its id: the page scrolls, the focus goes there, and a person who asks for
 * less motion gets no smooth scroll. */
export function jumpTo(id: string): void {
  const target = document.getElementById(id);
  if (!target) {
    return;
  }
  const calm = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView?.({ block: "start", behavior: calm ? "auto" : "smooth" });
  target.focus({ preventScroll: true });
}

// A region that scrolls takes the focus, so a keyboard can scroll it (WCAG 2.1.1).
const scrollable = { tabIndex: 0 } as const;

// ---- the page: contents, the text, the rail

export interface DocPageProps {
  /** The contents column (DocContents): from 700 px of room. */
  contents: ReactNode;
  /** Below that, the same contents as one menu above the text. */
  menu: ReactNode;
  /** "On this page" (DocOutline): only where there is room, from 1,080 px. */
  rail?: ReactNode | undefined;
  children: ReactNode;
}

export function DocPage({ contents, menu: narrow, rail, children }: DocPageProps) {
  return (
    <div className={css.page}>
      <div className={css.grid} data-rail={rail ? true : undefined}>
        <div className={css.contents}>{contents}</div>
        <div className={css.narrow}>{narrow}</div>
        <div className={css.main}>{children}</div>
        {rail ? <div className={css.rail}>{rail}</div> : null}
      </div>
    </div>
  );
}

export interface DocEntry {
  id: string;
  label: string;
  /** After the label: "12 min". */
  meta?: string | undefined;
  /** The number before the label, or a tick when it is read. */
  number?: number | undefined;
  href: string;
  onPress: () => void;
  current?: boolean | undefined;
  done?: boolean | undefined;
  icon?: IconName | undefined;
  /** The label is the course's own text (a lesson's title), never the app's: it is not translated. */
  verbatim?: boolean | undefined;
}

export interface DocGroup {
  id: string;
  label: string;
  entries: readonly DocEntry[];
}

export interface DocContentsProps {
  label: string;
  /** How much is read: a bar, and the figure in words. */
  progress?: { label: string; value: number; text: string } | undefined;
  groups: readonly DocGroup[];
  /** The word that follows the name of a read entry: "read". */
  readWord: string;
}

/** The contents: groups of entries that are links, the open one marked, each read one ticked and said in words. */
export function DocContents({ label, progress, groups, readWord }: DocContentsProps) {
  return (
    <nav className={css.nav} aria-label={label}>
      {progress ? (
        <div className={css.progress}>
          <span className={css.progressText}>{progress.text}</span>
          <progress className={css.bar} value={progress.value} max={1} aria-label={progress.label} />
        </div>
      ) : null}
      {groups.map((group) => (
        <div key={group.id} className={css.group}>
          <h2 className={css.groupTitle}>{group.label}</h2>
          <ul className={css.entries}>
            {group.entries.map((entry) => (
              <li key={entry.id}>
                <NavLink className={css.entry} href={entry.href} onPress={entry.onPress} current={entry.current ? "page" : undefined}>
                  <span className={css.mark} data-done={entry.done || undefined} aria-hidden="true">
                    {entry.done ? <Icon name="check" size={14} /> : entry.icon ? <Icon name={entry.icon} size={14} /> : entry.number}
                  </span>
                  <span className={css.entryText} translate={entry.verbatim ? "no" : undefined} dir="auto">
                    {entry.label}
                  </span>
                  {entry.meta ? <span className={css.entryMeta}>{entry.meta}</span> : null}
                  {entry.done ? <span className={css.sr}>{`, ${readWord}`}</span> : null}
                </NavLink>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

export interface DocOutlineProps {
  label: string;
  items: readonly { id: string; label: string }[];
}

/** "On this page": the headings of the open lesson; pressing one scrolls to it. */
export function DocOutline({ label, items }: DocOutlineProps) {
  return (
    <nav className={css.outline} aria-label={label}>
      <h2 className={css.groupTitle}>{label}</h2>
      <ul className={css.entries}>
        {items.map((item) => (
          <li key={item.id}>
            <button type="button" className={css.outlineItem} onClick={() => jumpTo(item.id)} translate="no" dir="auto">
              {item.label}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export interface DocHeaderProps {
  /** The lesson's title: the heading of the text. */
  title: string;
  /** The level, in a word: "Basic". */
  level: string;
  /** The time it takes to read: "12 min". */
  minutes: string;
  /** The lesson's actions: Mark as read. */
  actions?: ReactNode | undefined;
  /** The shorter line under it: the summary. */
  summary?: string | undefined;
}

/** The lesson's header: it stays at the top of the page while the lesson scrolls under it. */
export function DocHeader({ title, level, minutes, actions, summary }: DocHeaderProps) {
  return (
    <header className={css.header}>
      <div className={css.headerRow}>
        <div className={css.headerTitles}>
          <h2 className={css.headerTitle} translate="no" dir="auto">
            {title}
          </h2>
          <span className={css.headerMeta}>
            <span>{level}</span>
            <span aria-hidden="true"> · </span>
            <span>{minutes}</span>
          </span>
        </div>
        {actions ? <div className={css.headerActions}>{actions}</div> : null}
      </div>
      {summary ? (
        <p className={css.summary} translate="no" dir="auto">
          {summary}
        </p>
      ) : null}
    </header>
  );
}

// ---- the text

export function DocBody({ children }: { children: ReactNode }) {
  return <article className={css.body}>{children}</article>;
}

export function DocHeading({ id, children }: { id: string; children: string }) {
  return (
    <h3 id={id} className={css.heading} tabIndex={-1} translate="no" dir="auto">
      {children}
    </h3>
  );
}

export function DocParagraph({ children }: { children: ReactNode }) {
  return (
    <p className={css.paragraph} translate="no" dir="auto">
      {children}
    </p>
  );
}

export function DocList({ items }: { items: readonly ReactNode[] }) {
  return (
    <ul className={css.list} translate="no" dir="auto">
      {items.map((item, index) => (
        <li key={index} className={css.item}>
          {item}
        </li>
      ))}
    </ul>
  );
}

export interface DocCodeProps {
  /** The block's name for a screen reader: "Code, bash". */
  label: string;
  title?: string | undefined;
  language: string;
  children: string;
}

export function DocCode({ label, title, language, children }: DocCodeProps) {
  return (
    <figure className={css.figure}>
      <figcaption className={css.caption}>
        <span className={css.captionTitle} translate="no" dir="auto">
          {title ?? ""}
        </span>
        <span className={css.language} translate="no">
          {language}
        </span>
      </figcaption>
      <Code label={label}>{children}</Code>
    </figure>
  );
}

const CALLOUT_ICON: Record<"info" | "tip" | "warning" | "example", IconName> = {
  info: "info",
  tip: "sparkles",
  warning: "alert",
  example: "book",
};

export interface DocCalloutProps {
  tone: "info" | "tip" | "warning" | "example";
  /** What it is, in a word: Tip, Warning, Note, Example. State is never colour alone. */
  kind: string;
  title: string;
  children: string;
}

export function DocCallout({ tone, kind, title, children }: DocCalloutProps) {
  return (
    <div className={css.callout} data-tone={tone} role="note" aria-label={`${kind}: ${title}`}>
      <span className={css.calloutKind}>
        <Icon name={CALLOUT_ICON[tone]} size={14} />
        {kind}
      </span>
      <strong className={css.calloutTitle} translate="no" dir="auto">
        {title}
      </strong>
      <p className={css.calloutText} translate="no" dir="auto">
        {children}
      </p>
    </div>
  );
}

export interface DocTableProps {
  label: string;
  head: readonly string[];
  rows: readonly (readonly string[])[];
}

/** A table of words: the cells wrap, the first column is the name of its row, and a table wider than the text
 * scrolls inside itself. */
export function DocTable({ label, head, rows }: DocTableProps) {
  return (
    <div className={css.tableWrap} role="region" aria-label={label} {...scrollable}>
      <table className={css.table} translate="no">
        <caption className={css.sr}>{label}</caption>
        <thead>
          <tr>
            {head.map((title) => (
              <th key={title} scope="col" className={css.th} dir="auto">
                {title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, row) => (
            <tr key={`${row}:${cells[0] ?? ""}`}>
              {cells.map((cell, column) =>
                column === 0 ? (
                  <th key={head[column] ?? column} scope="row" className={css.rowHead} dir="auto">
                    {cell}
                  </th>
                ) : (
                  <td key={head[column] ?? column} className={css.td} dir="auto">
                    {cell}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export interface DocTermsProps {
  label: string;
  items: readonly { term: string; meaning: string; onOpen?: (() => void) | undefined }[];
}

/** The key terms of a lesson: each is a name and its meaning in this lesson; a name the glossary defines opens there. */
export function DocTerms({ label, items }: DocTermsProps) {
  return (
    <dl className={css.terms} aria-label={label}>
      {items.map((item) => (
        <div key={item.term} className={css.termItem}>
          <dt className={css.termName} translate="no" dir="auto">
            {item.onOpen ? (
              <button type="button" className={css.termButton} onClick={item.onOpen}>
                {item.term}
              </button>
            ) : (
              item.term
            )}
          </dt>
          <dd className={css.termMeaning} translate="no" dir="auto">
            {item.meaning}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export interface DocNextProps {
  /** "Next lesson". */
  label: string;
  title: string;
  href: string;
  onPress: () => void;
}

export function DocNext({ label, title, href, onPress }: DocNextProps) {
  return (
    <NavLink className={css.next} href={href} onPress={onPress}>
      <span className={css.nextLabel}>{label}</span>
      <span className={css.nextTitle} translate="no" dir="auto">
        {title}
      </span>
      <Icon name="arrowRight" size={14} />
    </NavLink>
  );
}

// ---- a word that opens its definition

export interface DocTermLinkProps {
  /** The word as the lesson writes it. */
  children: string;
  /** The glossary's term and what it means: the popover's name and text. */
  term: string;
  meaning: string;
  notes?: string | undefined;
  /** "Open in the glossary". */
  openLabel: string;
  onOpen: () => void;
  /** Drawn open from the start: an address that names the term. */
  defaultOpen?: boolean | undefined;
}

const TABBABLE = 'input:not([disabled]), button:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])';

/** A word of a lesson that the glossary defines: a quiet underline, and a press (or Enter) opens a small card with
 * the definition. The card closes on a press outside and on Escape, and the focus goes back to the word. */
export function DocTermLink({ children, term, meaning, notes, openLabel, onOpen, defaultOpen }: DocTermLinkProps) {
  const id = useId();
  // The card is drawn inside the paragraph, whose text is the course's own and never translated: its button is the app's.
  const t = useT();
  const { platform } = useDevice();
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const [trigger, setTrigger] = useState<HTMLButtonElement | null>(null);
  const pressed = useRef(false);
  const close = useCallback(() => setOpen(false), []);
  const { popup, style, sheet } = usePopup(open, close, trigger, "bottom", "start");
  useEffect(() => {
    if (open && pressed.current) {
      popup.current?.focus();
    }
    pressed.current = false;
  }, [open, popup]);
  // Tab past the card's last control closes it and goes on from the word.
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    const box = popup.current;
    if (event.key !== "Tab" || !box?.contains(document.activeElement)) {
      return;
    }
    const stops = Array.from(box.querySelectorAll<HTMLElement>(TABBABLE));
    const on = document.activeElement;
    const edge = event.shiftKey ? stops[0] : stops[stops.length - 1];
    if (stops.length === 0 || on === edge || (event.shiftKey && on === box)) {
      if (event.shiftKey) {
        event.preventDefault();
      }
      trigger?.focus();
      close();
    }
  });
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  return (
    <>
      <button
        ref={setTrigger}
        type="button"
        className={css.word}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={open ? `${id}-card` : undefined}
        onClick={() => {
          pressed.current = !open;
          setOpen(!open);
        }}
      >
        {children}
      </button>
      {open ? (
        <Portal anchor={trigger}>
          {sheet ? <div className={menu.scrim} aria-hidden="true" /> : null}
          <div
            ref={popup}
            id={`${id}-card`}
            className={`${menu.popup} ${css.card}`}
            style={style}
            data-sheet={sheet || undefined}
            data-platform={platform}
            role="dialog"
            aria-label={term}
            tabIndex={-1}
          >
            <strong className={css.cardTerm} translate="no" dir="auto">
              {term}
            </strong>
            <p className={css.cardMeaning} translate="no" dir="auto">
              {meaning}
            </p>
            {notes ? (
              <p className={css.cardNotes} translate="no" dir="auto">
                {notes}
              </p>
            ) : null}
            <Button
              variant="link"
              size="sm"
              label={t(openLabel)}
              onPress={() => {
                close();
                onOpen();
              }}
            />
          </div>
        </Portal>
      ) : null}
    </>
  );
}

// ---- the search

export interface DocSearchProps {
  /** The field's name. */
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string | undefined;
}

/** The search field of the page: the key / goes to it from anywhere that is not a field, Escape empties it. */
export function DocSearch({ label, value, onChange, placeholder }: DocSearchProps) {
  const input = useRef<HTMLInputElement>(null);
  const { platform } = useDevice();
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }
      const target = event.target as HTMLElement | null;
      if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) {
        return;
      }
      event.preventDefault();
      input.current?.focus();
      input.current?.select();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);
  return (
    <div className={css.search} data-touch={platform === "app" || undefined}>
      <Icon name="search" size={14} />
      <input
        ref={input}
        type="search"
        className={css.searchInput}
        aria-label={label}
        aria-keyshortcuts="/"
        value={value}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && value !== "") {
            event.preventDefault();
            event.stopPropagation();
            onChange("");
          }
        }}
      />
      {value === "" ? (
        <kbd className={css.slash} aria-hidden="true">
          /
        </kbd>
      ) : (
        <button type="button" className={css.clear} aria-label={`Clear ${label.toLowerCase()}`} onClick={() => onChange("")}>
          <Icon name="close" size={14} />
        </button>
      )}
    </div>
  );
}

/** Text with the matches of a search marked: a highlight, and bold for who cannot see colour. */
export function DocMarked({ runs }: { runs: readonly { text: string; hit: boolean }[] }) {
  return (
    <>
      {runs.map((run, index) =>
        run.hit ? (
          <mark key={index} className={css.found}>
            {run.text}
          </mark>
        ) : (
          run.text
        ),
      )}
    </>
  );
}

export interface DocResultProps {
  /** "Lesson 3" or "Term": what kind of result. */
  kind: string;
  title: ReactNode;
  /** Where in the lesson: the heading above the match. */
  section?: string | undefined;
  snippet: ReactNode;
  href: string;
  onPress: () => void;
}

/** One result of a search: a link to the lesson or the term. */
export function DocResult({ kind, title, section, snippet, href, onPress }: DocResultProps) {
  return (
    <li className={css.result}>
      <NavLink className={css.resultLink} href={href} onPress={onPress}>
        <span className={css.resultKind}>{kind}</span>
        <span className={css.resultTitle} translate="no" dir="auto">
          {title}
        </span>
        {section ? (
          <span className={css.resultSection} translate="no" dir="auto">
            {section}
          </span>
        ) : null}
        <span className={css.resultSnippet} translate="no" dir="auto">
          {snippet}
        </span>
      </NavLink>
    </li>
  );
}

export function DocResults({ label, children }: { label: string; children: ReactNode }) {
  return (
    <ul className={css.results} aria-label={label}>
      {children}
    </ul>
  );
}

// ---- the glossary

export interface DocJumpProps {
  label: string;
  letters: readonly { letter: string; enabled: boolean }[];
}

/** A to Z: a letter that has terms scrolls to them; a letter without any is off. */
export function DocJump({ label, letters }: DocJumpProps) {
  return (
    <nav className={css.jump} aria-label={label}>
      {letters.map(({ letter, enabled }) => (
        <button key={letter} type="button" className={css.jumpLetter} disabled={!enabled} onClick={() => jumpTo(`letter-${letter}`)}>
          {letter}
        </button>
      ))}
    </nav>
  );
}

/** The title of the terms under one letter. */
export function DocLetter({ letter, children }: { letter: string; children: ReactNode }) {
  return (
    <section className={css.letter} aria-labelledby={`letter-${letter}`}>
      <h3 id={`letter-${letter}`} className={css.letterTitle} tabIndex={-1}>
        {letter}
      </h3>
      <div className={css.termRows}>{children}</div>
    </section>
  );
}

export interface DocTermRowProps {
  id: string;
  term: ReactNode;
  /** The first words of the definition, on the closed row. */
  brief: ReactNode;
  /** The topic in a word. */
  topic: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}

/** A term that opens in place: the row is a button; its definition and where it is used come under it. */
export function DocTermRow({ id, term, brief, topic, open, onToggle, children }: DocTermRowProps) {
  const panel = useId();
  return (
    <div id={`term-${id}`} className={css.termRow} data-open={open || undefined}>
      <h4 className={css.termHeading}>
        <button type="button" className={css.termToggle} aria-expanded={open} aria-controls={panel} onClick={onToggle}>
          <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
          <span className={css.termTitle} translate="no" dir="auto">
            {term}
          </span>
          <span className={css.termBrief} translate="no" dir="auto">
            {brief}
          </span>
          <span className={css.termTopic}>{topic}</span>
        </button>
      </h4>
      {open ? (
        <div id={panel} className={css.termPanel}>
          {children}
        </div>
      ) : null}
    </div>
  );
}

export function DocUsed({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={css.used}>
      <span className={css.usedLabel}>{label}</span>
      <span className={css.usedLinks}>{children}</span>
    </div>
  );
}
