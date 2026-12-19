import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useBusy, useSlowTitle } from "./busy";
import { useDevice } from "./device";
import { NavLink, type NavTarget } from "./navlink";
import { Spinner } from "./spinner";
import type { Tone } from "./text";
import css from "./sectiontabs.module.css";

// The tabs of a section: Research, Live and Agents each have views, and a view is a link, so its address is the page.
// The row sits under the page's title and stays in sight while the page scrolls. The workspace tells the pages which
// tabs the open address has (`SectionNavProvider`), so a page only says its title, its meta line and its actions.
//
//   <SectionHeader title="Runs" meta="42 runs, 2 running" actions={<Button .../>} section="research" view="runs" />
//
// `Screen` draws the same header by itself on the PC when the address belongs to a section, from its `title`,
// `subtitle` (the meta line) and `aside` (the actions): a screen built on it needs no change to get its tabs.

export interface SectionTab extends NavTarget {
  id: string;
  label: string;
  /** "page": this address; "true": a page of this view (a detail); false: another view. */
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

export interface SectionNav {
  section: string;
  /** The view the open address belongs to. */
  view: string | null;
  /** "Research views". */
  label: string;
  tabs: readonly SectionTab[];
  /** A control that sits at the end of the actions row of the pages of some views (the period picker of Research). */
  trailing?: { views: readonly string[]; node: ReactNode } | undefined;
}

const SectionNavContext = createContext<SectionNav | null>(null);

/** The workspace gives the pages the tabs of the open address; leave it out and a page draws no tabs. */
export function SectionNavProvider({ value, children }: { value: SectionNav | null; children: ReactNode }) {
  return <SectionNavContext.Provider value={value}>{children}</SectionNavContext.Provider>;
}

export const useSectionNav = (): SectionNav | null => useContext(SectionNavContext);

export interface SectionTabsProps {
  label: string;
  tabs: readonly SectionTab[];
  /** The id of the tab pressed whose page is on its way: a spinner shows on it and the row takes no second press. Left out, the
   * row works it out from the reads the press starts. */
  pending?: string | undefined;
  /** The wait has lasted `SLOW_PRESS_MS`, drawn so (the gallery): the tab pressed has the title "Still working...". */
  slow?: boolean | undefined;
}

/** A row of links, one per view: arrow keys, Home and End move the focus, Enter opens. One tab is in the Tab order
 * (the open one), so the row is a single stop. It scrolls sideways, with a fade at the end that has more. */
export function SectionTabs({ label, tabs, pending, slow = false }: SectionTabsProps) {
  const { platform } = useDevice();
  const { busy, slow: waitedLong, detail, press } = useBusy({ key: `section-tabs:${label}`, supersede: true });
  const waiting = pending ?? (busy ? detail : undefined);
  const slowTitle = useSlowTitle(waiting !== undefined && (slow || waitedLong));
  const current = tabs.find((tab) => tab.current === "page") ?? tabs.find((tab) => tab.current);
  const [active, setActive] = useState<string | null>(null);
  const stop = active !== null && tabs.some((tab) => tab.id === active) ? active : (current ?? tabs[0])?.id;
  const scroller = useRef<HTMLUListElement>(null);
  const [fade, setFade] = useState({ start: false, end: false });
  const measure = () => {
    const box = scroller.current;
    if (!box) {
      return;
    }
    const start = Math.abs(box.scrollLeft) > 1;
    const end = Math.abs(box.scrollLeft) + box.clientWidth < box.scrollWidth - 1;
    setFade((was) => (was.start === start && was.end === end ? was : { start, end }));
  };
  useEffect(() => {
    measure();
    const box = scroller.current;
    if (!box || typeof ResizeObserver === "undefined") {
      return undefined;
    }
    const watch = new ResizeObserver(measure);
    watch.observe(box);
    return () => watch.disconnect();
  });
  const currentId = current?.id;
  useEffect(() => {
    // The open tab is brought into view when the row does not fit.
    const link = scroller.current?.querySelector<HTMLElement>("a[aria-current]");
    if (link && scroller.current && scroller.current.scrollWidth > scroller.current.clientWidth) {
      scroller.current.scrollLeft = Math.max(0, link.offsetLeft - scroller.current.clientWidth / 2 + link.offsetWidth / 2);
    }
  }, [currentId]);
  // The arrow keys move the focus between the links: the list listens for them, as its links are the stops.
  useEffect(() => {
    const box = scroller.current;
    const onKey = (event: globalThis.KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey) {
        return;
      }
      const links = Array.from(box?.querySelectorAll<HTMLElement>("a") ?? []);
      const at = links.findIndex((link) => link === document.activeElement);
      if (at === -1 || !box) {
        return;
      }
      const rtl = getComputedStyle(box).direction === "rtl";
      const forward = rtl ? "ArrowLeft" : "ArrowRight";
      const back = rtl ? "ArrowRight" : "ArrowLeft";
      const to =
        event.key === forward ? (at + 1) % links.length : event.key === back ? (at - 1 + links.length) % links.length : event.key === "Home" ? 0 : event.key === "End" ? links.length - 1 : null;
      if (to !== null) {
        event.preventDefault();
        links[to]?.focus();
      }
    };
    box?.addEventListener("keydown", onKey);
    return () => box?.removeEventListener("keydown", onKey);
  }, []);
  return (
    <nav className={css.tabs} aria-label={label} data-platform={platform} data-fade-start={fade.start || undefined} data-fade-end={fade.end || undefined}>
      <ul ref={scroller} className={css.list} aria-busy={waiting !== undefined || undefined} onScroll={measure}>
        {tabs.map((tab) => (
          <li key={tab.id}>
            <NavLink
              className={css.tab}
              href={tab.href}
              onPress={() => {
                // Only the tab pressed takes no second press while its page is on its way; another tab takes its place.
                if (waiting !== tab.id) {
                  press(tab.onPress, tab.id);
                }
              }}
              busy={waiting === tab.id}
              {...(waiting === tab.id && slowTitle ? { title: slowTitle } : {})}
              current={tab.current}
              tabIndex={tab.id === stop ? 0 : -1}
              onFocus={() => setActive(tab.id)}
            >
              <span className={css.slot} aria-hidden="true">
                {waiting === tab.id ? <Spinner size="sm" /> : null}
              </span>
              <span className={css.label} data-label={tab.label}>{tab.label}</span>
              {tab.count ? (
                <>
                  {" "}
                  <span className={css.count} data-tone={tab.count.tone} title={tab.count.hint}>
                    {tab.count.label} <span className={css.hidden}>{tab.count.hint}</span>
                  </span>
                </>
              ) : null}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

export interface SectionHeaderProps {
  title: string;
  /** One muted line under the title: what the page holds, its counts, the time of the data. */
  meta?: ReactNode | undefined;
  /** The page's actions, at the end of the title line: the one primary action first. */
  actions?: ReactNode | undefined;
  /** The section whose tabs are drawn under the header, and the view the page is (a detail passes its list's view). */
  section?: string | undefined;
  view?: string | undefined;
  /** The way back, before the title. */
  back?: ReactNode | undefined;
  /** The level of the title: 1 for the page's main, 2 for a page beside another. */
  level?: 1 | 2 | undefined;
}

/** The top of a page of a section: the title, the meta line and the actions, then the tabs of the section. It
 * gives its parts as siblings (a header and the tabs), so the tabs can stay in sight while the page scrolls. */
export function SectionHeader({ title, meta, actions, section, view, back, level = 1 }: SectionHeaderProps) {
  const nav = useSectionNav();
  const tabs = nav && (section === undefined || nav.section === section) ? nav : null;
  const marked = tabs
    ? view === undefined || view === tabs.view
      ? tabs.tabs
      : tabs.tabs.map((tab) => ({ ...tab, current: tab.id === view ? ("page" as const) : (false as const) }))
    : [];
  const Heading = level === 1 ? "h1" : "h2";
  // The control of the views that have one: at the end of the page's own actions, on the page of the view (not on its details).
  const own = marked.find((tab) => tab.current === "page")?.id;
  const trailing = tabs?.trailing && own !== undefined && tabs.trailing.views.includes(own) ? tabs.trailing.node : null;
  const row = actions || trailing ? (
    <>
      {actions}
      {trailing}
    </>
  ) : null;
  return (
    <>
      <header className={css.header}>
        {back ? <div className={css.back}>{back}</div> : null}
        <div className={css.titles}>
          <Heading className={css.title} dir="auto">
            {title}
          </Heading>
          {meta ? <span className={css.meta}>{meta}</span> : null}
        </div>
        {row ? <div className={css.actions}>{row}</div> : null}
      </header>
      {tabs && marked.length > 0 ? <SectionTabs label={tabs.label} tabs={marked} /> : null}
    </>
  );
}
