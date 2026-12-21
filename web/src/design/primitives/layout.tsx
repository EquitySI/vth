import { createContext, useContext, useEffect, type ReactNode } from "react";
import { useT } from "../../i18n";
import { Button } from "./controls";
import { useDevice, useShellSlots } from "./device";
import { Icon } from "./icons";
import { Dot, type DotTone } from "./mobile";
import css from "./layout.module.css";
import { SectionHeader, useSectionNav } from "./sectiontabs";
import { Heading } from "./text";

export type Space = 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8;

/** Whether the screen is in the focused pane (or the only one). Only that one is the page's main. */
// `tabs`: this pane draws the section's tabs. Two panes side by side: the page (the first, three fifths) draws them,
// whichever pane has the focus, so they are never cut by the narrow pane beside it.
const PaneContext = createContext<{ focused: boolean; tabs: boolean }>({ focused: true, tabs: true });

export function PaneProvider({ focused, tabs = focused, children }: { focused: boolean; tabs?: boolean | undefined; children: ReactNode }) {
  return <PaneContext.Provider value={{ focused, tabs }}>{children}</PaneContext.Provider>;
}

export interface ScreenProps {
  title: string;
  /** A line under the title: the object's id, a count, the time of the data. */
  subtitle?: string | undefined;
  /** The way back, shown before the title. */
  back?: { label: string; onPress: () => void } | undefined;
  /** Shown after the title: a live status or the screen's actions. */
  aside?: ReactNode | undefined;
  /** The phone and tablet's large page title; the PC ignores this and the three below. */
  large?: boolean | undefined;
  /** Under a large title: the state of what the page is about, before the subtitle. */
  status?: { tone: DotTone; label: string; announce?: boolean | undefined } | undefined;
  /** Under a large title: the paired PC and whether it answers. */
  host?: boolean | undefined;
  /** Under a large title: the open tab's views (a tab's own pages, not a page opened from them). */
  views?: boolean | undefined;
  /** What floats at the bottom of the screen: a FloatingBar. */
  dock?: ReactNode | undefined;
  /** A page of one object (an agent) that has tabs of its own: the way back, the title and its line, with no tabs of the
   * section above them. */
  own?: boolean | undefined;
  children: ReactNode;
}

/** One screen: its title (the page's only h1 and the document title), the way back, the content.
 * In a pane that is not focused it is a region with an h2, so a page keeps one main and one h1. */
export function Screen({ title, subtitle, back, aside, large, status, host, views, dock, own, children }: ScreenProps) {
  const { focused, tabs } = useContext(PaneContext);
  const { platform, classic } = useDevice();
  const t = useT();
  useEffect(() => {
    if (focused) {
      document.title = `${t(title)} - Vector Trading`;
    }
  }, [focused, title, t]);
  const slots = useShellSlots();
  // On the PC a page of a section draws its title with the section's tabs under it (SectionHeader).
  const nav = useSectionNav();
  const tabbed = platform === "pc" && tabs && !own && nav !== null && nav.tabs.length > 0;
  const big = platform === "app" && !classic && Boolean(large);
  const titled = focused ? <h1 className={css.title} dir="auto">{title}</h1> : <h2 className={css.title} dir="auto">{title}</h2>;
  const header = big ? (
    <header className={css.largeHeader}>
      {back ? (
        <button type="button" className={css.largeBack} aria-label={back.label} onClick={back.onPress}>
          <Icon name="chevronLeft" size={22} />
        </button>
      ) : null}
      <div className={css.largeRow}>
        <div className={css.largeTitles}>
          {titled}
          {host && slots.host ? (
            <span className={css.context}>
              <Dot
                tone={slots.host.tone}
                label={
                  <>
                    <span translate="no">{slots.host.name}</span> · <span>{slots.host.word}</span>
                  </>
                }
              />
            </span>
          ) : status ? (
            <span className={css.context}>
              <Dot
                tone={status.tone}
                label={
                  <>
                    <span role={status.announce ? "status" : undefined}>{status.label}</span>
                    {subtitle ? (
                      <>
                        {" · "}
                        <span>{subtitle}</span>
                      </>
                    ) : null}
                  </>
                }
              />
            </span>
          ) : subtitle ? (
            <span className={css.context}>{subtitle}</span>
          ) : null}
        </div>
        {aside ? <div className={css.aside}>{aside}</div> : null}
      </div>
      {views ? slots.views : null}
    </header>
  ) : tabbed ? (
    <SectionHeader
      title={title}
      level={focused ? 1 : 2}
      meta={subtitle}
      actions={aside}
      back={back ? <Button label={back.label} icon="chevronLeft" variant="ghost" size="sm" onPress={back.onPress} /> : undefined}
    />
  ) : (
    <header className={css.header}>
      {back ? (
        <span className={css.back}>
          <Button label={back.label} icon="chevronLeft" variant="ghost" size={platform === "pc" ? "sm" : undefined} onPress={back.onPress} />
        </span>
      ) : null}
      <div className={css.titles}>
        {focused ? <h1 className={css.title}>{title}</h1> : <h2 className={css.title}>{title}</h2>}
        {subtitle ? <span className={css.subtitle}>{subtitle}</span> : null}
      </div>
      {aside ? <div className={css.aside}>{aside}</div> : null}
    </header>
  );
  const body = <div className={css.body}>{children}</div>;
  const foot = big && dock ? <div className={css.dock}>{dock}</div> : null;
  return focused ? (
    <main className={css.screen} data-platform={platform} data-large={big || undefined}>
      {header}
      {body}
      {foot}
    </main>
  ) : (
    <section className={css.screen} data-platform={platform} data-large={big || undefined} aria-label={title}>
      {header}
      {body}
      {foot}
    </section>
  );
}

export interface StackProps {
  gap?: Space | undefined;
  direction?: "column" | "row" | undefined;
  align?: "start" | "center" | "end" | "stretch" | "baseline" | undefined;
  justify?: "start" | "center" | "end" | "between" | undefined;
  wrap?: boolean | undefined;
  /** Takes the room that is left in a row. */
  grow?: boolean | undefined;
  /** A form: on the PC the column is no wider than `layout.form` (640 px), on the start edge. The app keeps the full width. */
  readable?: boolean | undefined;
  children: ReactNode;
}

const flex = {
  start: "flex-start",
  center: "center",
  end: "flex-end",
  stretch: "stretch",
  baseline: "baseline",
  between: "space-between",
};

/** Flex layout, the same model as React Native: a column by default. */
export function Stack(props: StackProps) {
  const { gap = 3, direction = "column", align = "stretch", justify = "start", wrap = false, grow = false, readable = false, children } = props;
  const { platform } = useDevice();
  return (
    <div
      className={css.stack}
      data-grow={grow || undefined}
      data-readable={(readable && platform === "pc") || undefined}
      style={{
        gap: `var(--space-${gap})`,
        flexDirection: direction,
        alignItems: flex[align],
        justifyContent: flex[justify],
        flexWrap: wrap ? "wrap" : "nowrap",
      }}
    >
      {children}
    </div>
  );
}

/** Takes the room that is left, so what follows it sits at the end of a row. */
export function Spacer() {
  return <span className={css.spacer} aria-hidden="true" />;
}

export interface GridProps {
  /** The narrowest a column gets, in px; columns are added as the width allows. */
  min?: number | undefined;
  /** Instead of `min`: exactly this many equal columns, however wide the room (a plugin's view, which asks for them). */
  columns?: number | undefined;
  gap?: Space | undefined;
  children: ReactNode;
}

/** Equal columns as wide as the container allows: cards of a dashboard. */
export function Grid({ min = 240, columns, gap = 3, children }: GridProps) {
  return (
    <div
      className={css.grid}
      style={{
        gridTemplateColumns: columns ? `repeat(${columns}, minmax(0, 1fr))` : `repeat(auto-fit, minmax(min(${min}px, 100%), 1fr))`,
        gap: `var(--space-${gap})`,
      }}
    >
      {children}
    </div>
  );
}

/** Two columns where the container is wide enough (main, then side), one column below. */
export function Columns({
  main,
  side,
  ratio = "2:1",
}: {
  main: ReactNode;
  side: ReactNode;
  ratio?: "2:1" | "1:1" | "3:2" | "1:2" | undefined;
}) {
  return (
    <div className={css.columns}>
      <div className={css.columnsInner} data-ratio={ratio}>
        <div className={css.column}>{main}</div>
        <div className={css.column}>{side}</div>
      </div>
    </div>
  );
}

export interface CardProps {
  children: ReactNode;
  /** A heading inside the card (level 2 under the screen title, 3 inside another card). */
  title?: string | undefined;
  headingLevel?: 2 | 3 | undefined;
  /** Controls at the end of the heading. */
  actions?: ReactNode | undefined;
  padding?: Space | undefined;
  tone?: "default" | "raised" | "danger" | "warning" | "success" | "info" | undefined;
  /** A card that fills the height of its row, so cards in a row end at the same line. */
  fill?: boolean | undefined;
}

export function Card({ children, title, headingLevel = 2, actions, padding = 4, tone = "default", fill = false }: CardProps) {
  const headed = Boolean(title || actions);
  // The app draws a card as a grouped section: its heading over it, the card around what it says.
  const { platform, classic } = useDevice();
  const grouped = platform === "app" && !classic;
  return (
    <div className={css.card} data-tone={tone} data-fill={fill || undefined} data-grouped={grouped || undefined}>
      {headed ? (
        <div className={css.cardHeader} style={grouped ? undefined : { padding: `var(--space-2) var(--space-${padding}) 0` }}>
          {title ? <Heading level={headingLevel}>{title}</Heading> : <span />}
          {actions ? <div className={css.aside}>{actions}</div> : null}
        </div>
      ) : null}
      <div className={css.cardBody} style={grouped ? undefined : { padding: `var(--space-${headed ? 2 : padding}) var(--space-${padding}) var(--space-${padding})` }}>
        {children}
      </div>
    </div>
  );
}

/** A row of controls: filters at the start, actions at the end; wraps on a narrow screen. */
export function Toolbar({ start, end, label }: { start?: ReactNode; end?: ReactNode; label: string }) {
  return (
    <div className={css.toolbar} role="toolbar" aria-label={label}>
      <div className={css.toolbarGroup}>{start}</div>
      <div className={css.toolbarGroup}>{end}</div>
    </div>
  );
}

export function Divider() {
  return <hr className={css.divider} />;
}

/** A page of the phone and tablet outside their shell (pairing): the app's page tone and its safe areas. */
export function AppPage({ children }: { children: ReactNode }) {
  return useDevice().classic ? <>{children}</> : <div className={css.appPage}>{children}</div>;
}

/** The window a screen is shown in, narrower than the screen when asked: the gallery uses it to draw a
 * workspace in a 840 px window. Never wider than the page. */
export function WindowFrame({ width, children }: { width?: number | undefined; children: ReactNode }) {
  return (
    <div className={css.window} style={width ? { width: `min(${width}px, 100%)` } : undefined}>
      {children}
    </div>
  );
}
