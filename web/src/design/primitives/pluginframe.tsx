import type { ReactNode } from "react";
import { Icon, type IconName } from "./icons";
import css from "./pluginframe.module.css";

// What a plugin's tab is made of (COM-07): the bar above it (icon, version, state, the origins it may reach and its
// buttons), the quiet boundary around what the plugin draws, and the small mark of a live feed.

export interface PluginBarProps {
  icon: IconName;
  /** Who it is: the id and the owner's badge (PLG-25), between the icon and the version. */
  identity?: ReactNode;
  /** "1.0.0"; null while it is not known. */
  version: string | null;
  /** The state, as a Badge: a word and an icon. */
  status: ReactNode;
  /** The name of the origins' group: "May connect to". */
  originsLabel: string;
  /** Exact origins of the manifest (`wss://host`); none means the plugin has no network. */
  origins: readonly string[];
  /** What is shown when it may connect nowhere. */
  noOrigins: string;
  /** Reload, Retry now. */
  actions?: ReactNode;
  /** What the plugin sends, in one line under the bar: "Sends" and the sentence of its manifest. */
  sends?: string | undefined;
}

/** The title bar of a plugin's tab: the page's title is the Screen's; this is the line under it. On a narrow
 * screen the name and state come first, the origins below, the buttons below those. */
export function PluginBar({ icon, identity, version, status, originsLabel, origins, noOrigins, actions, sends }: PluginBarProps) {
  return (
    <div className={css.bar}>
      <div className={css.identity}>
        <span className={css.icon}>
          <Icon name={icon} size={16} />
        </span>
        {identity}
        {version ? <span className={css.version}>{`v${version}`}</span> : null}
        {status}
      </div>
      <div className={css.origins} role="group" aria-label={originsLabel}>
        <span className={css.lead} aria-hidden="true">
          {originsLabel}
        </span>
        {origins.length === 0 ? (
          <span className={css.none}>{noOrigins}</span>
        ) : (
          <ul className={css.list}>
            {origins.map((origin) => (
              <li key={origin} className={css.origin} translate="no">
                {origin}
              </li>
            ))}
          </ul>
        )}
      </div>
      {actions ? <div className={css.actions}>{actions}</div> : null}
      {sends ? (
        <p className={css.sends}>
          <span className={css.lead}>Sends</span>
          <span className={css.sendsText}>{sends}</span>
        </p>
      ) : null}
    </div>
  );
}

export interface PluginFrameProps {
  /** The frame's name for a screen reader: "Plugin frame". */
  label: string;
  /** One short line: what the sandbox allows. */
  caption: string;
  /** The plugin has no live feed: its picture stays, in grey. */
  dimmed?: boolean | undefined;
  /** The plugin is starting or reloading. */
  busy?: boolean | undefined;
  children: ReactNode;
}

/** The boundary around what a plugin draws. The host cannot style what is inside: it is the plugin's. */
export function PluginFrame({ label, caption, dimmed = false, busy = false, children }: PluginFrameProps) {
  return (
    <div className={css.frame} role="group" aria-label={label} aria-busy={busy || undefined}>
      <div className={css.caption}>
        <Icon name="lock" size={14} />
        <span className={css.captionText}>{caption}</span>
      </div>
      <div className={css.content} data-dimmed={dimmed || undefined}>
        {children}
      </div>
    </div>
  );
}

export interface LiveMarkProps {
  label: string;
  /** No blinking: the gallery, and a person who asked for less motion (the CSS also checks that). */
  still?: boolean | undefined;
}

/** "Live": a feed is arriving. The dot blinks unless motion is reduced; the word says it either way. */
export function LiveMark({ label, still = false }: LiveMarkProps) {
  return (
    <span className={css.live} data-still={still || undefined}>
      <span className={css.pulse} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
