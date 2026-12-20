import { useEffect, useState, type ReactNode } from "react";
import { DeviceProvider, useDevice } from "./device";
import { Icon, type IconName } from "./icons";
import { PaneProvider } from "./layout";
import { MainLinkProvider } from "./mainlink";
import { NavLink, type NavTarget } from "./navlink";
import { SectionNavProvider, SectionTabs, useSectionNav, type SectionNav } from "./sectiontabs";
import type { Tone } from "./text";
import css from "./workspace.module.css";

// The PC workspace (round 4 of Spec 16 section 14): the sidebar, a top bar of one line, one view under
// it and the Agent Dock beside the view. Nothing opens a tab or a window: a link changes the address.

export interface WorkspaceProps {
  /** Drawn while the sidebar shows. */
  sidebar?: ReactNode;
  topBar: ReactNode;
  /** Under the top bar: what is wrong with the connection. */
  banner?: ReactNode;
  /** Names the view: a new one starts at its top. */
  viewKey: string;
  children: ReactNode;
  /** The toast stack, drawn over the end of the view. */
  toasts?: ReactNode;
  /** Drawn while the Agent Dock is open: beside the view, or over it in a narrow window. */
  dock?: ReactNode;
  /** The tabs of the section the open address belongs to: the pages draw them under their title. */
  sectionNav?: SectionNav | null | undefined;
  /** The main does not answer (UX-10 W4): why nothing can be done. The view is the last copy, drawn grey, and its
   * actions and the top bar's are off with this reason. Null or left out: the main answers. */
  blocked?: string | null | undefined;
  /** This window is a remote of the main: the controls the main refuses from one are not drawn. */
  remote?: boolean | undefined;
}

export function Workspace({ sidebar, topBar, banner, viewKey, children, toasts, dock, sectionNav = null, blocked = null, remote = false }: WorkspaceProps) {
  return (
    <DeviceProvider value={{ platform: "pc", widthClass: "tabletWide" }}>
      <div className={css.workspace}>
        {sidebar}
        <div className={css.column}>
          <MainLinkProvider why={blocked} remote={remote}>
            {topBar}
          </MainLinkProvider>
          {banner ? <div className={css.banner}>{banner}</div> : null}
          <div className={css.body}>
            <div key={viewKey} className={css.view} data-stale={blocked ? true : undefined}>
              <MainLinkProvider why={blocked} remote={remote}>
                <SectionNavProvider value={sectionNav}>{children}</SectionNavProvider>
              </MainLinkProvider>
            </div>
            {toasts}
            {dock ? (
              <aside className={css.dock} aria-label="Agent Dock">
                {dock}
              </aside>
            ) : null}
          </div>
        </div>
      </div>
    </DeviceProvider>
  );
}

export interface ViewLink extends NavTarget {
  id: string;
  label: string;
  current: false | "page" | "true";
  /** A count after the label; `hint` says what it counts. */
  count?: { label: string; hint: string; tone: Tone } | undefined;
}

export interface TopBarProps {
  /** Shows the sidebar when it is hidden; leave out while it shows. */
  onShowSidebar?: (() => void) | undefined;
  /** At the start of the bar: which machine this is (the main chip). */
  lead?: ReactNode;
  /** The state and the actions at the end of the bar. */
  children: ReactNode;
}

/** One line: the way back to a hidden sidebar and, at the end, the state of the PC. Where you are is the
 * sidebar's mark and the screen's title. */
export function TopBar({ onShowSidebar, lead, children }: TopBarProps) {
  return (
    <header className={css.bar}>
      {onShowSidebar ? (
        <button type="button" className={css.barButton} aria-label="Show sidebar" title="Show sidebar (Ctrl+B)" onClick={onShowSidebar}>
          <Icon name="panelLeft" size={16} />
        </button>
      ) : null}
      {lead}
      <div className={css.end}>{children}</div>
    </header>
  );
}

export interface BarLinkProps extends NavTarget {
  icon: IconName;
  /** The words beside the icon. */
  text: string;
  /** What a narrow bar shows of them; part of the words, so the name still holds what is seen. */
  short: string;
  tone?: Tone | undefined;
  title?: string | undefined;
}

/** A state of the top bar that opens where it is explained: "Paper running". */
export function BarLink({ icon, text, short, tone, title, href, onPress }: BarLinkProps) {
  return (
    <NavLink className={css.barItem} href={href} onPress={onPress} label={title ?? text} title={title ?? text}>
      <span className={css.tone} data-tone={tone}>
        <Icon name={icon} size={14} />
        <span className={css.barText}>{text}</span>
        <span className={css.barShort}>{short}</span>
      </span>
    </NavLink>
  );
}

/** Something that is wrong, in words; it is read out when it appears. */
export function BarNote({ icon, text, tone, title }: { icon: IconName; text: string; tone: Tone; title?: string | undefined }) {
  return (
    <span className={css.note} data-tone={tone} role="status" title={title}>
      <Icon name={icon} size={14} />
      <span>{text}</span>
    </span>
  );
}

export interface BarToggleProps {
  icon: IconName;
  label: string;
  pressed: boolean;
  /** A dot on it: something goes on behind. The label says what. */
  busy?: boolean | undefined;
  onPress: () => void;
}

/** An icon button of the top bar that opens and closes a panel. */
export function BarToggle({ icon, label, pressed, busy, onPress }: BarToggleProps) {
  return (
    <button type="button" className={css.barButton} aria-label={label} title={label} aria-pressed={pressed} onClick={onPress}>
      <Icon name={icon} size={16} />
      {busy ? <span className={css.busy} aria-hidden="true" /> : null}
    </button>
  );
}

export interface BarCopyProps {
  /** The button's name: "Copy address". */
  label: string;
  /** What goes to the clipboard. */
  value: string;
  /** Drawn already answered. */
  defaultAnswer?: "copied" | "failed" | undefined;
}

/** An icon button of the top bar that copies the view's address and says what happened, in words, under the bar.
 * Without a clipboard (a page served without TLS from another machine) the address is there to select. Give it
 * `key={value}`, so another view starts unanswered. */
export function BarCopy({ label, value, defaultAnswer }: BarCopyProps) {
  const [answer, setAnswer] = useState<"copied" | "failed" | null>(defaultAnswer ?? null);
  useEffect(() => {
    if (answer === null || answer === defaultAnswer) {
      return undefined;
    }
    if (answer === "copied") {
      const timer = setTimeout(() => setAnswer(null), 2_500);
      return () => clearTimeout(timer);
    }
    const onKey = (event: KeyboardEvent) => (event.key === "Escape" ? setAnswer(null) : undefined);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [answer, defaultAnswer]);
  const copy = () => {
    const written = navigator.clipboard?.writeText(value);
    if (written) {
      written.then(
        () => setAnswer("copied"),
        () => setAnswer("failed"),
      );
    } else {
      setAnswer("failed");
    }
  };
  return (
    <span className={css.copyBox}>
      <button type="button" className={css.barButton} aria-label={label} title={label} onClick={copy}>
        <Icon name={answer === "copied" ? "check" : "link"} size={16} />
      </button>
      <span className={answer ? css.copyAnswer : css.hidden} role="status">
        {answer === "copied" ? "Address copied" : answer === "failed" ? "Could not copy. Select the address:" : ""}
        {answer === "failed" ? (
          <input className={css.copyValue} readOnly aria-label="Address of this view" value={value} onFocus={(event) => event.target.select()} />
        ) : null}
      </span>
    </span>
  );
}

/** The accounts that trade and their Halt button, kept together. */
export function BarGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={css.group} role="group" aria-label={label}>
      {children}
    </div>
  );
}

export function BarGroupText({ children }: { children: ReactNode }) {
  return <span className={css.groupText}>{children}</span>;
}

/** Two parts of one view: beside each other, or one under the other where the view is narrow. The screen
 * of `main` holds the page's heading. */
export function SideBySide({ first, second, main = "first" }: { first: ReactNode; second?: ReactNode; main?: "first" | "second" }) {
  const nav = useSectionNav();
  const { platform } = useDevice();
  // Two panes on the PC: the section's tabs run above both, at the whole width, so the narrower pane never cuts them.
  const above = Boolean(second) && platform === "pc" && nav !== null && nav.tabs.length > 0 ? nav : null;
  return (
    <div className={css.sidesFrame}>
      {above ? (
        <div className={css.sidesTabs}>
          <SectionTabs label={above.label} tabs={above.tabs} />
        </div>
      ) : null}
      <div className={css.sides} data-split={second ? "" : undefined}>
        <div className={css.side}>
          <PaneProvider focused={!second || main === "first"} tabs={above === null}>
            {first}
          </PaneProvider>
        </div>
        {second ? (
          <div className={css.side}>
            <PaneProvider focused={main === "second"} tabs={false}>
              {second}
            </PaneProvider>
          </div>
        ) : null}
      </div>
    </div>
  );
}
