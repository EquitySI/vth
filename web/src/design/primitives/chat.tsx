import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import css from "./chat.module.css";
import { useDevice } from "./device";
import { Icon } from "./icons";

// The frame of an agent's conversation: the Chat page and the Agent Dock share the header, the day separator, the bar over
// the composer while a reply is written, and Copy.

// The transcript scrolls, so a keyboard has to reach it (WCAG 2.1.1; axe: scrollable-region-focusable).
const scrollable = { tabIndex: 0 } as const;

/** Keeps the end of a transcript in view whenever `follow` changes: a new message, a longer reply, another chat. */
function useFollow(follow: string | undefined) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (follow !== undefined && box.current) {
      box.current.scrollTop = box.current.scrollHeight;
    }
  }, [follow]);
  return box;
}

export interface ChatLayoutProps {
  /** The page's h1: who the conversation is with. */
  title: string;
  /** The session dropdown. */
  picker?: ReactNode | undefined;
  /** Under the title, where there is no dropdown to show it: the chat's own title. */
  subtitle?: string | undefined;
  /** What runs the chat; a narrow header leaves it to the composer's dropdown. */
  meta?: string | undefined;
  /** Home, Scheduled: on a narrow header they take a line of their own. */
  badges?: ReactNode | undefined;
  actions?: ReactNode | undefined;
  /** Stays under the header while the transcript scrolls. */
  banner?: ReactNode | undefined;
  children: ReactNode;
  /** The content is a transcript: the log a screen reader follows. */
  log?: boolean | undefined;
  footer?: ReactNode | undefined;
  follow?: string | undefined;
  /** A phone's way back to the list of chats. */
  back?: { label: string; onPress: () => void } | undefined;
}

/** The Chat page: a one-line header, one centred column that scrolls, and the composer held at the bottom. It takes
 * the height it is given, so the page itself never scrolls. */
export function ChatLayout({ title, subtitle, picker, meta, badges, actions, banner, children, log = false, footer, follow, back }: ChatLayoutProps) {
  const { platform } = useDevice();
  const transcript = useFollow(follow);
  useEffect(() => {
    document.title = "Chat - Vector Trading";
  }, []);
  return (
    <main className={css.page} data-platform={platform}>
      <header className={css.bar}>
        {back ? (
          <button type="button" className={css.back} aria-label={back.label} onClick={back.onPress}>
            <Icon name="chevronLeft" size={22} />
          </button>
        ) : null}
        {subtitle ? (
          <div className={css.titles}>
            <h1 className={css.name} dir="auto">
              {title}
            </h1>
            <span className={css.subtitle} dir="auto">
              {subtitle}
            </span>
          </div>
        ) : (
          <h1 className={css.name} dir="auto">
            {title}
          </h1>
        )}
        {picker ? <div className={css.picker}>{picker}</div> : null}
        {meta ? <span className={css.meta}>{meta}</span> : null}
        {badges ? <div className={css.badges}>{badges}</div> : null}
        {actions ? <div className={css.actions}>{actions}</div> : null}
      </header>
      {banner ? <div className={css.banner}>{banner}</div> : null}
      <div ref={transcript} className={css.scroll} {...(log ? { role: "log", "aria-label": "Messages", ...scrollable } : {})}>
        <div className={css.column}>{children}</div>
      </div>
      {footer ? (
        <div className={css.foot}>
          <div className={css.footColumn}>{footer}</div>
        </div>
      ) : null}
    </main>
  );
}

export interface DockFrameProps {
  /** The bot, the session dropdown and Close. */
  header: ReactNode;
  /** The transcript, or a message that stands in for it. */
  children: ReactNode;
  /** The composer. */
  footer: ReactNode;
  label: string;
  /** The transcript scrolls to its end whenever this changes. */
  follow?: string | undefined;
}

export function DockFrame({ header, children, footer, label, follow }: DockFrameProps) {
  const transcript = useFollow(follow);
  return (
    <section className={css.dock} aria-label={label}>
      <div className={css.dockHeader}>{header}</div>
      <div ref={transcript} className={css.dockScroll} role="log" aria-label="Messages" {...scrollable}>
        {children}
      </div>
      <div className={css.dockFoot}>{footer}</div>
    </section>
  );
}

export function DaySeparator({ label }: { label: string }) {
  return (
    <div className={css.day} role="separator" aria-label={label}>
      <span>{label}</span>
    </div>
  );
}

export function CopyButton({ text, label = "Copy reply" }: { text: string; label?: string | undefined }) {
  const { platform } = useDevice();
  const [done, setDone] = useState<"copied" | "failed" | null>(null);
  useEffect(() => {
    if (done === null) {
      return undefined;
    }
    const timer = setTimeout(() => setDone(null), 2_000);
    return () => clearTimeout(timer);
  }, [done]);
  const copy = () => {
    // A page served without TLS from another machine has no clipboard.
    const written = navigator.clipboard?.writeText(text);
    if (written) {
      written.then(
        () => setDone("copied"),
        () => setDone("failed"),
      );
    } else {
      setDone("failed");
    }
  };
  return (
    <span className={css.copy}>
      <button type="button" className={css.iconButton} data-touch={platform === "app" || undefined} aria-label={label} title={label} onClick={copy}>
        <Icon name={done === "copied" ? "check" : "copy"} size={14} />
      </button>
      <span role="status">{done === "copied" ? "Copied" : done === "failed" ? "Could not copy" : ""}</span>
    </span>
  );
}

/** The slim bar above the composer while a reply is written. `elapsed` counts beside the words and is not read out
 * every second. */
export function ReplyBar({ children, action, elapsed }: { children: string; action?: ReactNode | undefined; elapsed?: string | undefined }) {
  return (
    <div className={css.replyBar}>
      <span className={css.pulse} aria-hidden="true" />
      <span className={css.replyText} role="status">
        {children}
      </span>
      {elapsed ? <span className={css.elapsed}>{elapsed}</span> : null}
      {action}
    </div>
  );
}
