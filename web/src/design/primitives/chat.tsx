import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import css from "./chat.module.css";
import { useDevice } from "./device";
import { Icon } from "./icons";
import { isAppAddress } from "./richparse";
import { openInApp } from "./richtext";

// The pieces of a bot conversation: the Chat page and the Bot Dock (the PC's, and the chat panel of a wide tablet)
// are built from the same transcript, composer and context chips.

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

export function BotAvatar({ name, busy = false }: { name: string; busy?: boolean | undefined }) {
  return (
    <span className={css.avatar} data-busy={busy || undefined} aria-hidden="true">
      {name.slice(0, 1).toUpperCase()}
    </span>
  );
}

export function DaySeparator({ label }: { label: string }) {
  return (
    <div className={css.day} role="separator" aria-label={label}>
      <span>{label}</span>
    </div>
  );
}

/** What the person wrote: a quiet bubble at the end side, with what was sent along above it. */
export function UserMessage({ label, above, children }: { label: string; above?: ReactNode | undefined; children: string }) {
  return (
    <article className={css.user} aria-label={label}>
      {above}
      <div className={css.bubble} dir="auto" translate="no">
        {children}
      </div>
    </article>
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

export interface ReplyMessageProps {
  /** Who answered and when, for a screen reader. */
  label: string;
  children: ReactNode;
  /** Under the reply; left out while it is being written. */
  time?: string | undefined;
  /** What Copy puts on the clipboard. */
  copy?: string | undefined;
}

/** What the bot wrote: full width, no bubble. */
export function ReplyMessage({ label, children, time, copy }: ReplyMessageProps) {
  return (
    <article className={css.reply} aria-label={label}>
      {children}
      {time || copy ? (
        <div className={css.replyFoot}>
          {copy ? <CopyButton text={copy} /> : null}
          {time ? <span>{time}</span> : null}
        </div>
      ) : null}
    </article>
  );
}

/** One muted line that opens to its details: what was sent with a message. */
export function Disclosure({ summary, children, defaultOpen }: { summary: string; children: ReactNode; defaultOpen?: boolean | undefined }) {
  const { platform } = useDevice();
  const [open, setOpen] = useState(Boolean(defaultOpen));
  const id = useId();
  return (
    <div className={css.disclosure}>
      <button
        type="button"
        className={css.summary}
        data-touch={platform === "app" || undefined}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        <span>{summary}</span>
        <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
      </button>
      {open ? (
        <div id={id} className={css.details}>
          {children}
        </div>
      ) : null}
    </div>
  );
}

export interface ContextChipProps {
  /** The page's path and query string. */
  address: string;
  /** Read before the address: what the chip says about it. */
  prefix?: string | undefined;
  /** Go there through the app's router; without it the link is an ordinary one. */
  onOpen?: ((address: string) => void) | undefined;
  onRemove?: (() => void) | undefined;
}

/** A page as context: its address, which goes there when pressed, and in the composer a button that drops it. */
export function ContextChip({ address, prefix, onOpen, onRemove }: ContextChipProps) {
  const { platform } = useDevice();
  const body = (
    <>
      <Icon name="link" size={14} />
      <span className={css.chipAddress} dir="ltr">
        {prefix ? <span className={css.hidden}>{prefix}</span> : null}
        {prefix ? " " : null}
        {address}
      </span>
    </>
  );
  return (
    <span className={css.chip} data-touch={platform === "app" || undefined}>
      {isAppAddress(address) ? (
        <a className={css.chipLink} href={address} title={address} onClick={openInApp(address, onOpen)}>
          {body}
        </a>
      ) : (
        <span className={css.chipLink}>{body}</span>
      )}
      {onRemove ? (
        <button type="button" className={css.chipRemove} aria-label={`Remove ${address}`} title="Remove" onClick={onRemove}>
          <Icon name="close" size={14} />
        </button>
      ) : null}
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

export interface ComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSend: () => void;
  placeholder: string;
  disabled?: boolean | undefined;
  sendDisabled?: boolean | undefined;
  /** A reply is being written: with `onStop` the round button stops it, without it the button waits. */
  running?: boolean | undefined;
  onStop?: (() => void) | undefined;
  /** The context chips, above the text. */
  chips?: ReactNode | undefined;
  /** The start of the bottom row: the + menu and the harness and model dropdown. */
  tools?: ReactNode | undefined;
  /** A line over the bottom row: the length counter. */
  note?: ReactNode | undefined;
  /** The muted line under the box: the computer, the harness and the model. */
  footnote?: string | undefined;
}

/** One rounded box: the context, a text area that grows to about eight lines, and a row of tools with Send. On the
 * PC Enter sends and Shift+Enter starts a line; a phone's Enter is a new line. */
export function Composer(props: ComposerProps) {
  const { value, onChange, onSend, placeholder, disabled, sendDisabled, running, onStop, chips, tools, note, footnote } = props;
  const { platform } = useDevice();
  const field = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const area = field.current;
    if (area) {
      area.style.height = "auto";
      area.style.height = `${area.scrollHeight}px`;
    }
  }, [value]);
  const ready = !disabled && !sendDisabled && !running && value.trim() !== "";
  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (platform === "pc" && event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (ready) {
        onSend();
      }
    }
  };
  const stop = running && onStop;
  return (
    <div className={css.composer}>
      <div className={css.box} data-disabled={disabled || undefined}>
        {chips ? <div className={css.chips}>{chips}</div> : null}
        <textarea
          ref={field}
          className={css.field}
          aria-label="Message"
          dir="auto"
          rows={1}
          value={value}
          placeholder={placeholder}
          disabled={disabled}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
        />
        {note ? <div className={css.note}>{note}</div> : null}
        <div className={css.tools}>
          <div className={css.toolsStart}>{tools}</div>
          <button
            type="button"
            className={css.send}
            data-touch={platform === "app" || undefined}
            aria-label={stop ? "Stop" : running ? "Sending" : "Send"}
            title={stop ? "Stop" : running ? "Sending" : "Send"}
            aria-busy={(running && !stop) || undefined}
            disabled={stop ? false : !ready}
            onClick={stop ? onStop : onSend}
          >
            {running && !stop ? <span className={css.spinner} aria-hidden="true" /> : <Icon name={stop ? "stop" : "arrowUp"} size={16} />}
          </button>
        </div>
      </div>
      {footnote ? (
        <p className={css.footnote}>
          <Icon name="server" size={14} />
          <span>{footnote}</span>
        </p>
      ) : null}
    </div>
  );
}
