import type { ReactNode } from "react";
import { useDevice } from "./device";
import css from "./feed.module.css";
import { Icon, type IconName } from "./icons";

// A feed: what happened, newest first, one item each. A narrow container draws a card per item; a wide one draws
// one bordered list with the time at the end. Each item is one button for what a tap does. The text keeps to four
// lines; the whole text is still read out.

export interface FeedItem {
  id: string;
  /** Not read yet: a dot before the item and bold text; "Unread" is read out first. */
  unread?: boolean | undefined;
  /** An item that needs the person now: tinted, and its badges say why (never colour alone). */
  tone?: "default" | "danger" | undefined;
  /** Just arrived: tinted with the accent; its badges say New. */
  highlight?: boolean | undefined;
  icon: IconName;
  /** Who or what it is about; a key is set in mono by the screen. */
  title: ReactNode;
  /** Badges after the title: severity, New. */
  badges?: ReactNode;
  /** What happened, verbatim. */
  text: ReactNode;
  /** The line under the text (wide: beside it): when, and what a tap does. */
  meta?: ReactNode;
  /** A tap on the item: the body is one button whose name is the item's own text, then `hint`. */
  onPress?: (() => void) | undefined;
  /** Read after the item's text, never drawn (what the button does). */
  hint?: string | undefined;
  /** The item is the one whose detail is open beside the list (a tablet). */
  selected?: boolean | undefined;
  /** A message under the item: a failure with its Try again. */
  notice?: ReactNode;
}

export interface FeedListProps {
  /** The list's name for screen readers. */
  label: string;
  items: readonly FeedItem[];
  /** The last list of a connection that is down: drawn quiet, in muted text, never by opacity. */
  dimmed?: boolean | undefined;
}

export function FeedList({ label, items, dimmed = false }: FeedListProps) {
  const { platform } = useDevice();
  return (
    <div className={css.wrap} data-dimmed={dimmed || undefined} data-touch={platform === "app" || undefined}>
      <ul className={css.list} aria-label={label}>
        {items.map((item) => {
          const content = (
            <>
              <span className={css.lead} aria-hidden={item.unread ? undefined : "true"}>
                {item.unread ? (
                  <>
                    <span className={css.dot} aria-hidden="true" />
                    <span className={css.hidden}>Unread. </span>
                  </>
                ) : null}
              </span>
              <span className={css.icon}>
                <Icon name={item.icon} size={16} />
              </span>
              <span className={css.main}>
                <span className={css.head}>
                  <span className={css.title}>{item.title}</span>
                  {item.badges ? <span className={css.badges}>{item.badges}</span> : null}
                </span>
                <span className={css.text}>{item.text}</span>
              </span>
              {item.meta ? <span className={css.meta}>{item.meta}</span> : null}
              {item.onPress && item.hint ? <span className={css.hidden}>{`. ${item.hint}`}</span> : null}
            </>
          );
          return (
            <li
              key={item.id}
              className={css.item}
              data-tone={item.tone}
              data-highlight={item.highlight || undefined}
              data-selected={item.selected || undefined}
              data-unread={item.unread || undefined}
            >
              <div className={css.card}>
                {item.onPress ? (
                  <button type="button" className={css.body} aria-current={item.selected ? "true" : undefined} onClick={item.onPress}>
                    {content}
                  </button>
                ) : (
                  <div className={css.body}>{content}</div>
                )}
              </div>
              {item.notice ? <div className={css.notice}>{item.notice}</div> : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export interface TimeAgoProps {
  /** The moment, as the server sends it. */
  iso: string;
  /** What is drawn: "2026-12-06 09:54" or "6 min ago". */
  text: string;
  /** The same moment in the other form, shown on hover and read out after the text: "(6 min ago)". */
  exact: string;
}

/** A time that keeps its other form: a `time` element with that form as its tooltip and as hidden text, so
 * nothing depends on hovering. */
export function TimeAgo({ iso, text, exact }: TimeAgoProps) {
  return (
    <time className={css.time} dateTime={iso} title={exact}>
      {text}
      <span className={css.hidden}>{` (${exact})`}</span>
    </time>
  );
}
